import base64
import urllib.request
import urllib.error
from urllib.parse import quote, urlencode
import json
import uuid
import math
import xml.etree.ElementTree as ET
import os
import re
import shutil
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from flask import (
    Flask, jsonify, request, render_template,
    session, redirect, url_for, g, send_from_directory
)
try:
    from flask_compress import Compress
except ImportError:
    Compress = None
from werkzeug.security import generate_password_hash, check_password_hash
from authlib.integrations.flask_client import OAuth

from oj.database import (
    connect, init_db, is_postgres_path,
    DB_INTEGRITY_ERRORS, DB_POOL_TIMEOUT_ERRORS,
    DB_UNAVAILABLE_ERRORS
)
from oj.job_queue import enqueue, QueueFullError, recover_pending, _prepare_freopen_source
from oj.judge import Judge0, JudgeError
from oj.admin import register_admin_routes
from oj.ai import register_ai_routes
from oj.history import (
    initialize_history,
    save_history,
    get_history,
    get_history_detail,
    restore_history_data,
    remove_duplicates,
)

_TRANSLATION_CACHE = {}
_TRANSLATION_CACHE_LOCK = threading.Lock()
_TRANSLATION_CACHE_LIMIT = 5000

# Short-lived, user-scoped cache for profile analytics.
_ANALYTICS_CACHE = {}
_ANALYTICS_CACHE_LOCK = threading.Lock()
_ANALYTICS_CACHE_TTL = 10


def translate_to_english(value):
    """Translate source text to English; return None when the provider is unavailable."""
    source = str(value or '').strip()
    if not source:
        return ''
    with _TRANSLATION_CACHE_LOCK:
        cached = _TRANSLATION_CACHE.get(source)
        if cached:
            return cached

    chunks = []
    remaining = source
    while len(remaining) > 3500:
        split_at = remaining.rfind('\\n', 0, 3500)
        if split_at < 1000:
            split_at = 3500
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:]
    if remaining:
        chunks.append(remaining)

    translated_chunks = []
    endpoint = os.getenv('OJ_TRANSLATION_ENDPOINT',
                         'https://translate.googleapis.com/translate_a/single')
    try:
        for chunk in chunks:
            query = urlencode({
                'client': 'gtx', 'sl': 'auto', 'tl': 'en', 'dt': 't', 'q': chunk
            })
            url = endpoint + ('&' if '?' in endpoint else '?') + query
            req = urllib.request.Request(
                url, headers={'User-Agent': 'TranTu-Online-Judge/1.0'}
            )
            with urllib.request.urlopen(req, timeout=12) as response:
                payload = json.loads(response.read().decode('utf-8'))
            translated_chunks.append(''.join(
                part[0] for part in payload[0]
                if isinstance(part, list) and part and isinstance(part[0], str)
            ))
        translated = ''.join(translated_chunks).strip()
        if not translated:
            return None
    except Exception:
        return None

    with _TRANSLATION_CACHE_LOCK:
        if len(_TRANSLATION_CACHE) >= _TRANSLATION_CACHE_LIMIT:
            _TRANSLATION_CACHE.clear()
        _TRANSLATION_CACHE[source] = translated
    return translated

def load_problems(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))

    if not isinstance(data, list):
        raise ValueError('Problems JSON phải là danh sách.')

    ids = set()
    for p in data:
        if not isinstance(p, dict):
            raise ValueError('Mỗi bài tập phải là một object.')

        pid = str(p.get('id', '')).strip()
        if not pid:
            raise ValueError('Có bài tập thiếu ID.')
        if pid in ids:
            raise ValueError('Trùng problem id: ' + pid)
        ids.add(pid)

        try:
            validate_problem(p)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise ValueError(
                'Dữ liệu bài ' + pid + ' không hợp lệ: ' + str(exc)
            ) from exc

    return data



def save_problems(data, path):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    if not isinstance(data, list):
        raise ValueError('Ngân hàng đề phải là danh sách.')

    ids = []
    for p in data:
        if not isinstance(p, dict):
            raise ValueError('Mỗi bài tập phải là một object.')
        pid = str(p.get('id', '')).strip()
        if not pid:
            raise ValueError('Có bài tập thiếu ID.')
        ids.append(pid)
        validate_problem(p)

    if len(ids) != len(set(ids)):
        raise ValueError('Có ID bài tập bị trùng.')

    content = json.dumps(data, ensure_ascii=False, indent=2)

    # Lưu lên GitHub nếu đã cấu hình token
    if os.getenv('GITHUB_TOKEN'):
        if not os.getenv('GITHUB_OWNER') or not os.getenv('GITHUB_REPO'):
            raise RuntimeError(
                'Thiếu GITHUB_OWNER hoặc GITHUB_REPO.'
            )

        branch = (os.getenv('GITHUB_BRANCH') or 'main').strip()

        # Đọc phiên bản mới nhất trên GitHub
        _, sha = github_read_problems()

        payload = {
            'message': 'Update problem bank from Online Judge',
            'content': base64.b64encode(
                content.encode('utf-8')
            ).decode('ascii'),
            'sha': sha,
            'branch': branch
        }

        github_request(
            '/contents/data/problems.json',
            method='PUT',
            payload=payload
        )

        # Xóa các file bổ sung sau khi đã gộp vào problems.json.
        for extra_name in ('problems_extra.json', 'problems_extra_bl_d.json'):
            try:
                extra_meta = github_request(
                    '/contents/data/' + extra_name + '?ref=' + quote(branch, safe='')
                )
                if isinstance(extra_meta, dict) and extra_meta.get('sha'):
                    github_request(
                        '/contents/data/' + extra_name,
                        method='DELETE',
                        payload={
                            'message': 'Merge supplemental problem bank',
                            'sha': extra_meta['sha'],
                            'branch': branch
                        }
                    )
            except Exception as exc:
                if '404' not in str(exc) and 'Not Found' not in str(exc):
                    raise

        # Kiểm tra dữ liệu đã lưu
        saved_data, _ = github_read_problems()

        if saved_data != data:
            raise RuntimeError(
                'Dữ liệu trên GitHub chưa khớp. '
                'Hãy tải lại trang và kiểm tra.'
            )

    # Ghi file cục bộ
    tmp = target.with_suffix(target.suffix + '.tmp')

    try:
        tmp.write_text(content, encoding='utf-8')
        tmp.replace(target)
    finally:
        if tmp.exists():
            tmp.unlink()


def github_request(path, method='GET', payload=None, raw=False):
    # Trim accidental whitespace/newlines copied into Render Environment.
    token = (os.getenv('GITHUB_TOKEN') or '').strip()
    owner = (os.getenv('GITHUB_OWNER') or '').strip()
    repo = (os.getenv('GITHUB_REPO') or '').strip()

    if not token or not owner or not repo:
        raise RuntimeError('Thiếu cấu hình GitHub.')

    url = f'https://api.github.com/repos/{owner}/{repo}{path}'

    headers = {
        'Authorization': f'Bearer {token}',
        'Accept': 'application/vnd.github.raw+json' if raw else 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'TranTu-Online-Judge/1.0'
    }

    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(payload).encode('utf-8')

    req = urllib.request.Request(
        url, data=body, headers=headers, method=method
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            response_text = response.read().decode('utf-8')
            return response_text if raw else (json.loads(response_text) if response_text else {})
    except urllib.error.HTTPError as e:
        detail = e.read().decode('utf-8', errors='replace')
        raise RuntimeError(f'GitHub API lỗi {e.code}: {detail}')


def github_read_problems():
    branch = quote((os.getenv('GITHUB_BRANCH') or 'main').strip(), safe='')
    result = github_request(
        '/contents/data/problems.json?ref=' + branch
    )

    if not isinstance(result, dict) or not result.get('sha'):
        raise RuntimeError('GitHub không trả về metadata hoặc SHA của data/problems.json.')

    sha = result['sha']
    content = result.get('content')
    encoding = result.get('encoding')

    if content and encoding == 'base64':
        raw_bytes = base64.b64decode(content)
        data = json.loads(raw_bytes.decode('utf-8-sig'))
    else:
        # Contents API omits inline content for files larger than 1 MB.
        # Raw media retrieves the full file without exposing the token.
        raw_text = github_request(
            '/contents/data/problems.json?ref=' + branch, raw=True
        )
        if not raw_text or not raw_text.strip():
            raise RuntimeError('GitHub trả về file data/problems.json rỗng.')
        data = json.loads(raw_text.lstrip('\\ufeff'))

    if not isinstance(data, list):
        raise ValueError('Problems JSON phải là danh sách.')

    # Bài bổ sung được lưu ở các file riêng để tránh vượt giới hạn payload.
    for extra_name in ('problems_extra.json', 'problems_extra_bl_d.json'):
        try:
            extra_path = '/contents/data/' + extra_name + '?ref=' + branch
            extra_meta = github_request(extra_path)
            if isinstance(extra_meta, dict) and extra_meta.get('sha'):
                extra_content = extra_meta.get('content')
                if extra_content and extra_meta.get('encoding') == 'base64':
                    extra_data = json.loads(base64.b64decode(extra_content).decode('utf-8-sig'))
                else:
                    extra_raw = github_request('/contents/data/' + extra_name + '?ref=' + branch, raw=True)
                    extra_data = json.loads(extra_raw.lstrip('\\ufeff')) if extra_raw else []
                if not isinstance(extra_data, list):
                    raise ValueError(extra_name + ' phải là danh sách.')
                data.extend(extra_data)
        except Exception as exc:
            if '404' not in str(exc) and 'Not Found' not in str(exc):
                raise

    ids = set()
    for problem in data:
        if not isinstance(problem, dict):
            raise ValueError('Mỗi bài trong GitHub phải là một object.')

        pid = str(problem.get('id', '')).strip()
        if not pid:
            raise ValueError('Có bài trong GitHub bị thiếu ID.')
        if pid in ids:
            raise ValueError('Trùng problem id trên GitHub: ' + pid)
        ids.add(pid)

        validate_problem(problem)

    return data, result['sha']


def validate_problem(p):
    if not isinstance(p, dict):
        raise ValueError('Dữ liệu bài tập phải là object.')

    if not str(p.get('id', '')).strip():
        raise ValueError('Bài tập thiếu ID.')

    if (
        not isinstance(p.get('title'), str)
        or not p['title'].strip()
        or not isinstance(p.get('statement'), str)
        or not p['statement'].strip()
    ):
        raise ValueError('Thiếu tiêu đề hoặc đề bài.')

    subtasks = p.get('subtasks')
    if not isinstance(subtasks, list) or not subtasks:
        raise ValueError('Bài phải có ít nhất một subtask.')

    try:
        total_score = float(p.get('total_score', 0))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Điểm tối đa không hợp lệ.') from exc

    if not math.isfinite(total_score) or total_score <= 0:
        raise ValueError('Điểm tối đa phải là số dương hữu hạn.')

    subtask_ids = set()
    subtask_scores = []

    for subtask in subtasks:
        if not isinstance(subtask, dict):
            raise ValueError('Mỗi subtask phải là object.')

        sid = str(subtask.get('id', '')).strip()
        name = str(subtask.get('name', '')).strip()
        if not sid or not name or sid in subtask_ids:
            raise ValueError('ID hoặc tên subtask thiếu/bị trùng.')
        subtask_ids.add(sid)

        try:
            score = float(subtask.get('score', 0))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('Điểm subtask không hợp lệ.') from exc

        if not math.isfinite(score) or score <= 0:
            raise ValueError('Điểm subtask phải là số dương hữu hạn.')

        # Mỗi subtask có thể ghi time_limit (giây) và
        # memory_limit (KB) riêng. Nếu bỏ trống, dùng giới hạn cấp bài
        # để tương thích các bài cũ.
        try:
            subtask_time = float(
                subtask.get('time_limit', p.get('time_limit', 1))
            )
            subtask_memory = float(
                subtask.get('memory_limit', p.get('memory_limit', 256000))
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('Time/Memory Limit của subtask không hợp lệ.') from exc

        if (
            not math.isfinite(subtask_time)
            or subtask_time < 0.1
            or subtask_time > 30
        ):
            raise ValueError('Time Limit mỗi subtask phải từ 0.1 đến 30 giây.')

        if (
            not math.isfinite(subtask_memory)
            or subtask_memory < 2048
        ):
            raise ValueError('Memory Limit mỗi subtask phải từ 2048 KB trở lên.')

        tests = subtask.get('tests')
        if not isinstance(tests, list) or not tests:
            raise ValueError('Mỗi subtask cần ít nhất một test.')

        for test in tests:
            # Hỗ trợ test sinh theo mẫu để lưu các test cực đại gọn trong Git.
            # Khi nạp bài, mẫu được bung thành input chuẩn trước khi chấm.
            if isinstance(test, dict) and 'generated' in test and 'input' not in test:
                spec = test.get('generated')
                if not isinstance(spec, dict):
                    raise ValueError('Cấu hình test sinh không hợp lệ.')
                try:
                    n = int(spec.get('n', 0))
                    pattern = spec.get('pattern')
                    step = int(spec.get('step', 1))
                    seed = int(spec.get('seed', 0))
                    overrides = spec.get('overrides', [])
                    if (
                        n <= 0 or n > 1000000
                        or not isinstance(pattern, list) or not pattern
                        or not isinstance(overrides, list)
                    ):
                        raise ValueError('Thông số test sinh nằm ngoài giới hạn.')
                    override_map = {}
                    for item in overrides:
                        if not isinstance(item, list) or len(item) != 2:
                            raise ValueError('Vị trí thay thế không hợp lệ.')
                        pos, value = int(item[0]), int(item[1])
                        if pos < 0 or pos >= n:
                            raise ValueError('Vị trí thay thế vượt quá n.')
                        override_map[pos] = value
                    chunks = []
                    chunk = []
                    for idx in range(n):
                        value = override_map.get(
                            idx, pattern[(idx * step + seed) % len(pattern)]
                        )
                        chunk.append(str(value))
                        if len(chunk) >= 10000:
                            chunks.append(' '.join(chunk))
                            chunk = []
                    if chunk:
                        chunks.append(' '.join(chunk))
                    test['input'] = str(n) + '\n' + ' '.join(chunks)
                    del test['generated']
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ValueError('Không thể sinh input cho test: ' + str(exc)) from exc

            if isinstance(test, dict) and 'generated_output' in test and not isinstance(test.get('output'), str):
                out_spec = test.get('generated_output')
                if not isinstance(out_spec, dict):
                    raise ValueError('Cấu hình output sinh không hợp lệ.')
                values = out_spec.get('values')
                repeat = int(out_spec.get('repeat', 0))
                if (
                    not isinstance(values, list) or not values
                    or repeat <= 0 or len(values) * repeat > 1000000
                ):
                    raise ValueError('Thông số output sinh nằm ngoài giới hạn.')
                values = [int(value) for value in values]
                if values != sorted(values):
                    raise ValueError('Output sinh phải được sắp xếp tăng dần.')
                test['output'] = ' '.join(
                    str(value) for value in values for _ in range(repeat)
                )
                del test['generated_output']

            if (
                not isinstance(test, dict)
                or not isinstance(test.get('input'), str)
                or not isinstance(test.get('output'), str)
            ):
                raise ValueError(
                    'Mỗi test phải có input và output dạng chuỗi.'
                )

        subtask_scores.append(score)

    if abs(sum(subtask_scores) - total_score) > 1e-9:
        raise ValueError('Tổng điểm subtasks phải bằng total_score.')

    set_freopen_settings(p)

def initialize_problem_file(app):
    target = Path(app.config['PROBLEMS_PATH'])
    target.parent.mkdir(parents=True, exist_ok=True)

    source = Path(__file__).parent / 'data' / 'problems.json'
    if not target.exists():
        if source.exists():
            if source.resolve() != target.resolve():
                shutil.copy2(source, target)
        else:
            target.write_text('[]', encoding='utf-8')

    # Merge bài bổ sung vào bản ngân hàng đề trên persistent disk ngay khi
    # khởi động. Nếu chỉ chờ background refresh, trang Khu bài tập có thể
    # trả về danh sách cũ trước khi GitHub được tải xong.
    extra_sources = [
        Path(__file__).parent / 'data' / 'problems_extra.json',
        Path(__file__).parent / 'data' / 'problems_extra_bl_d.json'
    ]
    try:
        current = json.loads(target.read_text(encoding='utf-8-sig'))
        if isinstance(current, list):
            known_ids = {
                str(item.get('id', '')).strip()
                for item in current if isinstance(item, dict)
            }
            changed = False
            for extra_source in extra_sources:
                if not extra_source.exists():
                    continue
                extra = json.loads(extra_source.read_text(encoding='utf-8-sig'))
                if not isinstance(extra, list):
                    continue
                for item in extra:
                    if not isinstance(item, dict):
                        continue
                    pid = str(item.get('id', '')).strip()
                    if pid and pid not in known_ids:
                        current.append(item)
                        known_ids.add(pid)
                        changed = True
            if changed:
                tmp = target.with_suffix(target.suffix + '.tmp')
                tmp.write_text(
                    json.dumps(current, ensure_ascii=False, indent=2),
                    encoding='utf-8'
                )
                tmp.replace(target)
                app.logger.info('Merged supplemental problems into local bank.')
    except Exception:
        app.logger.exception(
            'Không thể gộp các file bài tập bổ sung vào ngân hàng đề cục bộ.'
        )
def set_freopen_settings(p, old=None):
    old = old or {}

    use_freopen = p.get(
        'use_freopen',
        old.get('use_freopen', False)
    )

    if not isinstance(use_freopen, bool):
        raise ValueError('Thiết lập freopen không hợp lệ.')

    input_file = str(
        p.get('input_file', old.get('input_file', ''))
    ).strip()

    output_file = str(
        p.get('output_file', old.get('output_file', ''))
    ).strip()

    if use_freopen:
        if (
            not re.fullmatch(r'[A-Za-z0-9_-]+\.INP', input_file)
            or not re.fullmatch(r'[A-Za-z0-9_-]+\.OUT', output_file)
        ):
            raise ValueError(
                'Tên file phải có dạng TEN.INP và TEN.OUT.'
            )
    else:
        input_file = ''
        output_file = ''

    p['use_freopen'] = use_freopen
    p['input_file'] = input_file
    p['output_file'] = output_file


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)

    app.config.from_mapping(
        SECRET_KEY=os.getenv('SECRET_KEY', 'dev-change-me'),
        PERMANENT_SESSION_LIFETIME=timedelta(days=365),
        SESSION_REFRESH_EACH_REQUEST=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.getenv('RENDER', '').lower() == 'true',
        MAX_CONTENT_LENGTH=26 * 1024 * 1024,
        SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=1),
        COMPRESS_MIN_SIZE=500,
        COMPRESS_LEVEL=6,
        COMPRESS_ALGORITHM=['gzip'],
        DATABASE_PATH=os.getenv('DATABASE_URL') or os.getenv(
            'DATABASE_PATH',
            str(Path(app.instance_path) / 'online_judge.sqlite3')
        ),
        PROBLEMS_PATH=os.getenv(
            'PROBLEMS_PATH',
            str(Path(__file__).parent / 'data' / 'problems.json')
        ),
        PROBLEM_TRANSLATIONS_PATH=os.getenv(
            'PROBLEM_TRANSLATIONS_PATH',
            str(Path(__file__).parent / 'data' / 'problem_translations.en.json')
        ),
        JUDGE0_URL=os.getenv('JUDGE0_URL', 'https://ce.judge0.com').rstrip('/'),
        JUDGE0_API_KEY=os.getenv('JUDGE0_API_KEY', ''),
        ADMIN_USERNAME=os.getenv('ADMIN_USERNAME', 'admin'),
        ADMIN_PASSWORD=os.getenv('ADMIN_PASSWORD', ''),
        TESTING=False
    )

    if test_config:
        app.config.update(test_config)

    sample_run_lock = threading.Lock()
    sample_run_usage = {}

    @app.route('/googleb41680ca79493ff6.html', methods=['GET'])
    def google_site_verification():
        return app.response_class(
            'google-site-verification: googleb41680ca79493ff6.html',
            mimetype='text/plain'
        )

    # Nén HTML/JSON lớn để giảm thời gian truyền dữ liệu tới trình duyệt.
    if Compress is not None:
        Compress(app)

    # Ghi nhận request backend chậm để xác định điểm nghẽn trên Render.
    # Không ghi query string, cookie, session hay dữ liệu người dùng.
    @app.before_request
    def _trantu_start_request_timer():
        g._trantu_request_started = time.perf_counter()

    @app.after_request
    def _trantu_log_slow_request(response):
        started = getattr(g, '_trantu_request_started', None)
        if started is not None:
            elapsed_ms = (time.perf_counter() - started) * 1000
            if elapsed_ms >= 500:
                app.logger.warning(
                    'SLOW_REQUEST method=%s path=%s status=%s elapsed_ms=%.1f',
                    request.method,
                    request.path,
                    response.status_code,
                    elapsed_ms
                )
        return response
    # ==================== GOOGLE OAUTH ====================

    oauth = OAuth(app)
    google = None

    google_client_id = os.getenv('GOOGLE_CLIENT_ID')
    google_client_secret = os.getenv('GOOGLE_CLIENT_SECRET')

    if google_client_id and google_client_secret:
        google = oauth.register(
            name='google',
            client_id=google_client_id,
            client_secret=google_client_secret,
            server_metadata_url=(
                'https://accounts.google.com/.well-known/openid-configuration'
            ),
            client_kwargs={
                'scope': 'openid email profile'
            }
        )

    if not is_postgres_path(app.config['DATABASE_PATH']):
        Path(app.config['DATABASE_PATH']).parent.mkdir(
            parents=True, exist_ok=True
        )

    initialize_problem_file(app)
    app.logger.info(
        'Database backend: %s',
        'PostgreSQL' if is_postgres_path(app.config['DATABASE_PATH']) else 'SQLite'
    )
    init_db(app.config['DATABASE_PATH'])
    initialize_history(app.config['DATABASE_PATH'])


    # init_db() migrates the configured backend without wiping existing rows.

    if app.config.get('ADMIN_PASSWORD'):
        with connect(app.config['DATABASE_PATH']) as db:
            row = db.execute(
                'SELECT id FROM users WHERE username=?',
                (app.config['ADMIN_USERNAME'],)
            ).fetchone()
            if row:
                db.execute(
                    'UPDATE users SET is_admin=1, approved=1 WHERE id=?',
                    (row['id'],)
                )
            else:
                db.execute(
                    '''INSERT INTO users
                       (username, password_hash, is_admin, approved)
                       VALUES (?, ?, 1, 1)''',
                    (
                        app.config['ADMIN_USERNAME'],
                        generate_password_hash(app.config['ADMIN_PASSWORD'])
                    )
                )

   
    problems_cache = None
    problems_cache_lock = threading.Lock()
    problems_refreshing = False

    # Cache JSON rút gọn cho danh sách bài tập công khai.
    # Chỉ cache phía máy chủ; mọi thao tác ghi ngân hàng đề đều làm mất cache.
    public_problem_json_cache = {'time': 0.0, 'body': None}
    public_problem_json_cache_lock = threading.Lock()

    def invalidate_public_problem_json_cache():
        with public_problem_json_cache_lock:
            public_problem_json_cache['time'] = 0.0
            public_problem_json_cache['body'] = None

    # Cache ngắn cho các API được gọi thường xuyên. Dữ liệu điểm số có thể
    # trễ tối đa vài giây, đổi lại giảm nhiều lượt truy vấn DB lặp lại.
    contest_leaderboard_cache = {}
    contest_leaderboard_cache_lock = threading.Lock()
    leaderboard_cache = {'time': 0.0, 'rows': None}
    leaderboard_cache_lock = threading.Lock()
    contests_cache = {}
    contests_cache_lock = threading.Lock()
    progress_cache = {}
    progress_cache_lock = threading.Lock()

    def _refresh_problem_bank_in_background():
        nonlocal problems_cache, problems_refreshing

        try:
            data, _ = github_read_problems()
            with problems_cache_lock:
                problems_cache = data
            invalidate_public_problem_json_cache()
            app.logger.info(
                'Problem bank refreshed from GitHub: %s problems',
                len(data)
            )
        except Exception:
            app.logger.exception(
                'Không thể làm mới ngân hàng đề từ GitHub; '
                'tiếp tục dùng bản cache cục bộ.'
            )
        finally:
            with problems_cache_lock:
                problems_refreshing = False

    def problems(refresh=False):
        nonlocal problems_cache, problems_refreshing

        # Các thao tác quản trị cần dữ liệu mới nhất nên vẫn tải đồng bộ.
        if refresh:
            if os.getenv('GITHUB_TOKEN'):
                data, _ = github_read_problems()
            else:
                data = load_problems(app.config['PROBLEMS_PATH'])

            with problems_cache_lock:
                problems_cache = data
            invalidate_public_problem_json_cache()
            return data

        with problems_cache_lock:
            if problems_cache is not None:
                return problems_cache

            # Ưu tiên đọc file đã có ngay trên máy chủ, tránh để người dùng
            # phải chờ GitHub API mỗi lần Render vừa khởi động.
            try:
                data = load_problems(app.config['PROBLEMS_PATH'])
            except Exception:
                data = None

            if data is not None:
                problems_cache = data

                if os.getenv('GITHUB_TOKEN') and not problems_refreshing:
                    problems_refreshing = True
                    threading.Thread(
                        target=_refresh_problem_bank_in_background,
                        daemon=True
                    ).start()

                return problems_cache

        # Chỉ gọi GitHub đồng bộ nếu không có bản cache cục bộ hợp lệ.
        if os.getenv('GITHUB_TOKEN'):
            data, _ = github_read_problems()
        else:
            data = load_problems(app.config['PROBLEMS_PATH'])

        with problems_cache_lock:
            problems_cache = data
        return data

    def update_problems_cache(data):
        nonlocal problems_cache
        with problems_cache_lock:
            problems_cache = data
        invalidate_public_problem_json_cache()

    def published_problems():
        return [p for p in problems() if p.get('published', True) is not False]
        # ==================== INTERNAL PROBLEM TRANSLATIONS ====================
    # Translations are authored and version-controlled with the problem bank.
    # No third-party translation service or outbound HTTP request is used.

    admin2_username = os.getenv('ADMIN2_USERNAME', '').strip()
    admin2_password = os.getenv('ADMIN2_PASSWORD', '')

    if admin2_username and admin2_password:
        with connect(app.config['DATABASE_PATH']) as db:
            row = db.execute(
                'SELECT id FROM users WHERE username=?',
                (admin2_username,)
            ).fetchone()

            if row:
                db.execute(
                    'UPDATE users SET is_admin=1, approved=1 WHERE id=?',
                    (row['id'],)
                )
            else:
                db.execute(
                    '''INSERT INTO users
                       (username, password_hash, is_admin, approved)
                       VALUES (?, ?, 1, 1)''',
                    (
                        admin2_username,
                        generate_password_hash(admin2_password)
                    )
                )

    # Cache hồ sơ đăng nhập trong thời gian ngắn để giảm SELECT users lặp
    # lại khi người dùng chuyển trang. Thay đổi hồ sơ sẽ xóa cache ngay.
    _CURRENT_USER_CACHE_TTL = 10.0
    _CURRENT_USER_CACHE_LIMIT = 1000
    current_user_cache = {}
    current_user_cache_lock = threading.Lock()

    def current_user(db=None):
        # Cho phép route truyền kết nối đang mở để tránh mở DB lần thứ hai.
        if hasattr(g, '_trantu_current_user'):
            return g._trantu_current_user

        uid = session.get('user_id')
        if not uid:
            g._trantu_current_user = None
            return None

        now = time.monotonic()
        with current_user_cache_lock:
            cached = current_user_cache.get(uid)
            if cached and now - cached['time'] < _CURRENT_USER_CACHE_TTL:
                # Dict giữ thứ tự chèn; di chuyển key để dùng làm LRU.
                current_user_cache.pop(uid, None)
                current_user_cache[uid] = cached
                g._trantu_current_user = cached['user']
                return g._trantu_current_user

            if cached is not None:
                current_user_cache.pop(uid, None)

        query = '''SELECT id, username, is_admin, approved,
                          avatar_color, bio, created_at
                   FROM users WHERE id=?'''
        if db is None:
            try:
                with connect(app.config['DATABASE_PATH']) as conn:
                    row = conn.execute(query, (uid,)).fetchone()
            except DB_POOL_TIMEOUT_ERRORS as exc:
                app.logger.error(
                    'DATABASE_POOL_TIMEOUT while loading current user: %s',
                    exc
                )
                g._trantu_current_user = None
                return None
        else:
            row = db.execute(query, (uid,)).fetchone()

        user = dict(row) if row and row['approved'] else None
        g._trantu_current_user = user
        with current_user_cache_lock:
            current_user_cache.pop(uid, None)
            current_user_cache[uid] = {
                'time': time.monotonic(),
                'user': user
            }
            while len(current_user_cache) > _CURRENT_USER_CACHE_LIMIT:
                # Xóa key ít được truy cập gần đây nhất để giữ RAM ổn định.
                current_user_cache.pop(next(iter(current_user_cache)))

        return user

    def safe_next_url(value):
        value = str(value or '').strip()

        if not value.startswith('/'):
            return None

        if value.startswith('//') or '\\' in value:
            return None

        if any(ord(c) < 32 for c in value):
            return None

        return value

    def admin_required():
        user = current_user()
        return user if user and user['is_admin'] else None
    @app.context_processor
    def inject_current_user():
        return {'logged_in_user': current_user()}

    def parse_contest_time(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Thiếu thời gian bắt đầu hoặc kết thúc.')
        try:
            result = datetime.fromisoformat(value.strip())
        except ValueError:
            raise ValueError('Thời gian không hợp lệ.')
        if result.tzinfo is not None:
            raise ValueError('Hãy nhập thời gian địa phương.')
        return result

    def contest_state(contest):
        # Contest dates are stored as local ISO datetimes. A far-future
        # compatibility end date means the contest has no fixed end time.
        try:
            start_value = contest['start_time']
            start_time = datetime.fromisoformat(str(start_value))
        except (KeyError, TypeError, ValueError):
            start_time = None

        now = datetime.now()
        if start_time is not None and now < start_time:
            return 'upcoming'

        try:
            end_value = contest['end_time']
            end_time = datetime.fromisoformat(str(end_value))
        except (KeyError, TypeError, ValueError):
            end_time = None

        if end_time is not None and end_time.year < 9000 and now >= end_time:
            return 'ended'
        return 'running'

    


    def get_contest_data(contest_id, allow_hidden=False, db=None):
        # Dùng lại kết nối của route nếu có; tránh mở thêm kết nối DB.
        if db is None:
            with connect(app.config['DATABASE_PATH']) as conn:
                return get_contest_data(
                    contest_id, allow_hidden=allow_hidden, db=conn
                )

        contest = db.execute(
            'SELECT * FROM contests WHERE id=?',
            (contest_id,)
        ).fetchone()

        if not contest:
            return None

        if not contest['is_visible'] and not allow_hidden:
            return None

        ids = db.execute(
            '''SELECT problem_id, total_score FROM contest_problems
               WHERE contest_id=?
               ORDER BY position, problem_id''',
            (contest_id,)
        ).fetchall()

        custom_rows = db.execute(
            '''SELECT problem_id, title, statement,
                      input_desc, output_desc, total_score,
                      sample_input, sample_output, subtasks_json, attachments_json,
                      use_freopen, input_file, output_file
               FROM contest_custom_problems
               WHERE contest_id=?''',
            (contest_id,)
        ).fetchall()

        item = dict(contest)
        item['is_visible'] = bool(item['is_visible'])
        item['problem_ids'] = [r['problem_id'] for r in ids]

        bank = {str(p['id']): p for p in published_problems()}
        custom = {
            str(p['problem_id']): dict(p)
            for p in custom_rows
        }

        item['problems'] = []

        for row in ids:
            pid = str(row['problem_id'])

            if pid in custom:
                p = custom[pid]
                subtasks = json.loads(p.get('subtasks_json') or '[]')

                item['problems'].append({
                    'id': pid,
                    'title': p['title'],
                    'total_score': p['total_score'],
                    'is_custom': True,
                    'subtasks': [
                        {
                            'id': s['id'],
                            'name': s['name'],
                            'score': s['score'],
                            'constraints': s.get(
                                'constraints',
                                s.get('condition', '')
                            ),
                            'test_count': len(s.get('tests', []))
                        }
                        for s in subtasks
                    ],
                    'statement': p['statement'],
                    'input_desc': p['input_desc'],
                    'output_desc': p['output_desc'],
                    'sample_input': p['sample_input'] or '',
                    'sample_output': p['sample_output'] or '',
                    'attachments': json.loads(p.get('attachments_json') or '[]'),
                    'use_freopen': bool(p.get('use_freopen', 0)),
                    'input_file': p.get('input_file', ''),
                    'output_file': p.get('output_file', '')
                })

            elif pid in bank:
                p = bank[pid]

                item['problems'].append({
                    'id': pid,
                    'title': p.get('title', pid),
                    'total_score': row['total_score'],
                    'is_custom': False,
                    'subtasks': [
                        {
                            'id': s['id'],
                            'name': s['name'],
                            'score': s['score'],
                            'constraints': s.get(
                                'constraints',
                                s.get('condition', '')
                            ),
                            'test_count': len(s.get('tests', []))
                        }
                        for s in p.get('subtasks', [])
                    ],
                    'statement': p.get('statement', ''),
                    'input_desc': p.get('input_desc', ''),
                    'output_desc': p.get('output_desc', ''),
                    'sample_input': p.get('sample_input', ''),
                    'sample_output': p.get('sample_output', '')
                })

        item['state'] = contest_state(item)
        return item


    @app.get('/health')
    def health():
        # Liveness check phải thật nhẹ: không gọi GitHub API hoặc tải ngân hàng đề.
        # Tránh để health check chờ mạng ngoài trong lúc Render khởi động.
        loaded = problems_cache is not None
        return jsonify(
            ok=True,
            problem_bank_loaded=loaded,
            problem_count=len(problems_cache) if loaded else None
        )

    @app.get('/robots.txt')
    def robots_txt():
        return app.response_class(
            """User-agent: *
Allow: /
Disallow: /admin
Disallow: /profile
Disallow: /submission/

Sitemap: https://trantuantu-online-judge.onrender.com/sitemap.xml
""",
            mimetype='text/plain'
        )

    @app.get('/sitemap.xml')
    def sitemap_xml():
        urls = [
            'https://trantuantu-online-judge.onrender.com/',
            'https://trantuantu-online-judge.onrender.com/about',
            'https://trantuantu-online-judge.onrender.com/contests',
            'https://trantuantu-online-judge.onrender.com/leaderboard',
        ]

        for p in published_problems():
            pid = quote(str(p['id']), safe='')
            urls.append(
                'https://trantuantu-online-judge.onrender.com/problems/' + pid
            )

        # Loại URL trùng một lần sau khi đã thêm toàn bộ bài tập.
        urls = list(dict.fromkeys(urls))

        root = ET.Element(
            'urlset',
            xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'
        )

        for url in urls:
            item = ET.SubElement(root, 'url')
            ET.SubElement(item, 'loc').text = url

        xml = ET.tostring(
            root,
            encoding='utf-8',
            xml_declaration=True
        )

        return app.response_class(
            xml,
            mimetype='application/xml'
        )
        # ==================== GOOGLE LOGIN ====================

    @app.get('/auth/google')
    def google_login():
        if not google:
            return 'Google Login chưa được cấu hình.', 503

        next_url = safe_next_url(request.args.get('next'))
        if not next_url:
            next_url = safe_next_url(session.get('login_next'))

        if next_url:
            session['login_next'] = next_url

        redirect_uri = os.getenv('GOOGLE_REDIRECT_URI') or url_for(
            'google_callback',
            _external=True
        )

        return google.authorize_redirect(redirect_uri)

    @app.get('/auth/google/callback')
    def google_callback():
        if not google:
            return 'Google Login chưa được cấu hình.', 503

        try:
            token = google.authorize_access_token()

            info = token.get('userinfo')

            if not info:
                info = google.userinfo()

            google_sub = str(info.get('sub', '')).strip()
            email = str(info.get('email', '')).strip().lower()
            email_verified = info.get('email_verified', False)

            if not google_sub or not email or email_verified not in (
                True, 'true', 'True', 1
            ):
                return 'Không xác minh được tài khoản Google.', 400

            with connect(app.config['DATABASE_PATH']) as db:

                # Tìm tài khoản đã liên kết Google.
                row = db.execute(
                    'SELECT id FROM users WHERE google_sub=?',
                    (google_sub,)
                ).fetchone()

                # Nếu chưa có, tìm tài khoản cùng email để liên kết.
                if not row:
                    row = db.execute(
                        'SELECT id FROM users WHERE LOWER(email)=?',
                        (email,)
                    ).fetchone()

                    if row:
                        db.execute(
                            'UPDATE users SET google_sub=?, email=? WHERE id=?',
                            (google_sub, email, row['id'])
                        )

                # Nếu chưa tồn tại thì tạo tài khoản mới.
                if not row:
                    base = email.split('@')[0]
                    base = re.sub(r'[^A-Za-z0-9_]', '', base)
                    base = base[:24]

                    if len(base) < 3:
                        base = 'googleuser'

                    username = base
                    count = 1

                    while db.execute(
                        'SELECT id FROM users WHERE username=?',
                        (username,)
                    ).fetchone():
                        suffix = str(count)
                        username = base[:24 - len(suffix)] + suffix
                        count += 1

                    db.execute(
                        '''INSERT INTO users
                           (username, email, google_sub,
                            password_hash, is_admin, approved)
                           VALUES (?, ?, ?, ?, 0, 1)''',
                        (
                            username,
                            email,
                            google_sub,
                            generate_password_hash(os.urandom(32).hex())
                        )
                    )

                    row = db.execute(
                        'SELECT id FROM users WHERE google_sub=?',
                        (google_sub,)
                    ).fetchone()

            if not row:
                return 'Không thể tạo tài khoản Google.', 500

            next_url = safe_next_url(session.get('login_next'))

            session.clear()
            session.permanent = True
            session['user_id'] = row['id']

            return redirect(next_url or url_for('home'))

        except Exception:
            app.logger.exception('Lỗi đăng nhập Google')
            return 'Đăng nhập Google thất bại. Vui lòng thử lại.', 500

    @app.get('/login')
    def login_page():
        next_url = safe_next_url(request.args.get('next'))

        if next_url:
            session['login_next'] = next_url
        else:
            session.pop('login_next', None)

        if current_user():
            return redirect(next_url or url_for('home'))

        return render_template('login.html', next_url=next_url or '')

    @app.get('/favicon.ico')
    def favicon_ico():
        return redirect(url_for('static', filename='favicon.svg'), code=302)

    @app.get('/')
    def home():
        return render_template('index.html')

    @app.get('/problems')
    def problems_page():
        return render_template('problems.html')

    @app.get('/library')
    def library_page():
        user = current_user()
        return render_template(
            'library.html',
            is_admin=bool(user and user['is_admin'])
        )

    @app.get('/library/<int:contest_id>')
    def library_exam_detail(contest_id):
        user = current_user()
        return render_template(
            'library_exam_detail.html',
            contest_id=contest_id,
            is_admin=bool(user and user['is_admin'])
        )

    @app.get('/contests/<int:contest_id>/problem/<pid>')
    @app.get('/library/<int:contest_id>/problem/<pid>')
    def library_exam_problem(contest_id, pid):
        user = current_user()
        contest = get_contest_data(
            contest_id, allow_hidden=bool(user and user['is_admin'])
        )
        if not contest:
            return render_template('not_found.html'), 404
        item = next(
            (p for p in contest.get('problems', []) if str(p['id']) == str(pid)),
            None
        )
        if not item:
            return render_template('not_found.html'), 404
        bank_item = next(
            (p for p in problems() if str(p['id']) == str(pid)), None
        )
        problem = dict(bank_item or {})
        problem.update(item)
        problem['id'] = str(pid)

        # Chuẩn hóa dữ liệu bài trong thư viện trước khi dùng mẫu problem.html.
        # Bài tự tạo có thể không có các trường của ngân hàng bài tập thường.
        problem.setdefault('title', str(pid))
        problem.setdefault('category', 'Bài thi')
        problem.setdefault('difficulty', '')
        problem.setdefault('statement', '')
        problem.setdefault('input_format', problem.get('input_desc', ''))
        problem.setdefault('output_format', problem.get('output_desc', ''))
        problem.setdefault('explanation', '')
        problem.setdefault('author', '')
        problem.setdefault('created_by', 'Admin')
        problem.setdefault('time_limit', 1)
        problem.setdefault('memory_limit', 1024)
        problem.setdefault('total_score', item.get('total_score', 0))
        problem.setdefault('subtasks', [])
        problem.setdefault('sample_input', '')
        problem.setdefault('sample_output', '')
        if not isinstance(problem.get('subtasks'), list):
            problem['subtasks'] = []

        return render_template(
            'problem.html',
            problem=problem,
            contest_id=contest_id,
            contest_title=contest.get('title', ''),
            contest_source=request.path.startswith('/contests/')
        )

    @app.get('/problems/<pid>')
    @app.get('/problem/<pid>')
    def problem_page(pid):
        requested_id = str(pid).casefold()
        p = next(
            (x for x in published_problems()
             if str(x.get('id', '')).casefold() == requested_id),
            None
        )
        if p:
            return render_template('problem.html', problem=p)
        return render_template('not_found.html'), 404

    @app.get('/problems/<pid>/submit')
    def submit_problem_page(pid):
        contest_id = request.args.get('contest_id', type=int)
        user = current_user()
        p = None

        if contest_id is not None:
            # Bài tự tạo trong thư viện không nằm trong problems.json.
            # Lấy bài từ đúng contest để trang nộp hỗ trợ cả bài tự tạo.
            contest = get_contest_data(
                contest_id,
                allow_hidden=bool(user and user['is_admin'])
            )
            if contest:
                item = next(
                    (
                        x for x in contest.get('problems', [])
                        if str(x.get('id')) == str(pid)
                    ),
                    None
                )
                if item:
                    bank_item = next(
                        (
                            x for x in problems()
                            if str(x.get('id')) == str(pid)
                        ),
                        None
                    )
                    p = dict(bank_item or {})
                    p.update(item)
                    p['id'] = str(pid)
                    p.setdefault('category', 'Bài thi')
                    p.setdefault('difficulty', '')
                    p.setdefault('statement', '')
                    p.setdefault(
                        'input_format',
                        p.get('input_desc', '')
                    )
                    p.setdefault(
                        'output_format',
                        p.get('output_desc', '')
                    )
                    p.setdefault('time_limit', 1)
                    p.setdefault('memory_limit', 1024)
                    p.setdefault('total_score', 0)
                    p.setdefault('subtasks', [])
                    p.setdefault('sample_input', '')
                    p.setdefault('sample_output', '')
                    if not isinstance(p.get('subtasks'), list):
                        p['subtasks'] = []
        else:
            requested_id = str(pid).casefold()
            p = next(
                (x for x in published_problems()
                 if str(x.get('id', '')).casefold() == requested_id),
                None
            )

        if not p:
            return render_template('not_found.html'), 404

        return render_template(
            'submit_problem.html',
            problem=p,
            contest_id=contest_id,
            user_id=(user.get('id') if user else 'guest')
        )


    @app.post('/api/admin/problems')
    def admin_create_bank_problem():
        if not admin_required():
            return jsonify(error='Chỉ admin mới được tạo bài tập.'), 403

        data = request.get_json(silent=True) or {}
        try:
            pid = str(data.get('id', '')).strip()
            if not pid:
                return jsonify(error='Vui lòng nhập mã bài.'), 400
            if any(str(p.get('id')) == pid for p in problems()):
                return jsonify(error='Mã bài đã tồn tại trong ngân hàng.'), 409

            item = {
                'id': pid,
                'title': str(data.get('title', '')).strip(),
                'statement': str(data.get('statement', '')).strip(),
                'input_format': str(data.get('input_format', '')).strip(),
                'output_format': str(data.get('output_format', '')).strip(),
                'sample_input': str(data.get('sample_input', '')),
                'sample_output': str(data.get('sample_output', '')),
                'category': str(data.get('category', 'Tự tạo')).strip() or 'Tự tạo',
                'difficulty': str(data.get('difficulty', 'Trung bình')).strip(),
                'author': str(current_user().get('username', 'Admin')),
                'published': True,
                'time_limit': float(data.get('time_limit', 1)),
                'memory_limit': int(data.get('memory_limit', 256000)),
                'total_score': float(data.get('total_score', 10)),
                'use_freopen': bool(data.get('use_freopen', False)),
                'input_file': str(data.get('input_file', '')),
                'output_file': str(data.get('output_file', '')),
                'subtasks': data.get('subtasks', [])
            }
            validate_problem(item)
            bank = list(problems())
            bank.append(item)
            save_problems(bank, app.config['PROBLEMS_PATH'])
            update_problems_cache(bank)
            return jsonify(ok=True, id=pid, message='Đã thêm bài vào danh sách bài tập thường.'), 201
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            return jsonify(error=str(exc)), 400
        except Exception as exc:
            app.logger.exception('Không thể tạo bài tập thường')
            return jsonify(error='Không thể lưu bài tập: ' + str(exc)), 500

    @app.get('/api/problems')
    def api_problems():
        now = time.monotonic()
        with public_problem_json_cache_lock:
            cached_body = public_problem_json_cache['body']
            if (
                cached_body is None
                or now - public_problem_json_cache['time'] >= 15
            ):
                payload = [
                    {
                        'id': p['id'],
                        'title': p['title'],
                        'category': p.get('category', ''),
                        'difficulty': p.get('difficulty', ''),
                        'exam_set': p.get('exam_set', ''),
                        'tags': sorted({
                            {'Số học cơ bản': 'Số học', 'Rẽ nhánh': 'Điều kiện',
                             'Max': 'Tìm giá trị lớn nhất'}.get(tag, tag)
                            for tag in p.get('tags', [])
                            if tag not in {'Tính toán', 'Tính tổng', 'Tính tích', 'Duyệt đoạn'}
                        }, key=lambda tag: tag.casefold()),
                        'total_score': p['total_score'],
                        'subtasks_count': len(p.get('subtasks', [])),
                        'time_limit': p.get('time_limit', 1)
                    }
                    for p in published_problems()
                ]
                cached_body = json.dumps(
                    payload, ensure_ascii=False, separators=(',', ':')
                )
                public_problem_json_cache['body'] = cached_body
                public_problem_json_cache['time'] = now

        response = app.response_class(cached_body, mimetype='application/json')
        # Cache nội bộ giúp giảm xử lý lặp; trình duyệt luôn hỏi máy chủ để
        # nhận bài mới ngay sau khi quản trị viên cập nhật ngân hàng đề.
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
        return response

    @app.get('/api/problems/<pid>')
    def api_problem(pid):
        requested_id = str(pid).casefold()
        p = next(
            (x for x in published_problems()
             if str(x.get('id', '')).casefold() == requested_id),
            None
        )
        if not p:
            return jsonify(error='Không tìm thấy bài'), 404
        public = {k: v for k, v in p.items() if k != 'subtasks'}
        public['subtasks'] = [
            {'id': s['id'], 'name': s['name'], 'score': s['score']}
            for s in p['subtasks']
        ]
        return jsonify(public)

    # English problem statements are served from the local translation catalogue.
    # Library problems share this page, so resolve them from their visible contest
    # when contest_id is supplied instead of looking only in the global problem bank.
    @app.get('/api/problems/<pid>/translation')
    def translate_problem_page(pid):
        contest_id = request.args.get('contest_id', type=int)

        if contest_id is not None:
            user = current_user()
            contest = get_contest_data(
                contest_id,
                allow_hidden=bool(user and user['is_admin'])
            )
            if not contest:
                return jsonify(error='Không tìm thấy cuộc thi'), 404

            item = next(
                (
                    problem for problem in contest.get('problems', [])
                    if str(problem.get('id')) == str(pid)
                ),
                None
            )
            if not item:
                return jsonify(error='Không tìm thấy bài trong cuộc thi'), 404

            bank_item = next(
                (problem for problem in problems()
                 if str(problem.get('id')) == str(pid)),
                None
            )
            p = dict(bank_item or {})
            p.update(item)
            p['id'] = str(pid)
            p.setdefault('title', str(pid))
            p.setdefault('statement', '')
            p.setdefault('input_format', p.get('input_desc', ''))
            p.setdefault('output_format', p.get('output_desc', ''))
            p.setdefault('explanation', '')
            p.setdefault('category', 'Contest')
            p.setdefault('difficulty', '')
            p.setdefault('author', '')
            p.setdefault('created_by', 'Admin')
        else:
            requested_id = str(pid).casefold()
            p = next(
                (x for x in published_problems()
                 if str(x.get('id', '')).casefold() == requested_id),
                None
            )
            if not p:
                return jsonify(error='Không tìm thấy bài'), 404

        catalogue_path = Path(app.config['PROBLEM_TRANSLATIONS_PATH'])
        try:
            catalogue = json.loads(catalogue_path.read_text(encoding='utf-8'))
            if not isinstance(catalogue, dict):
                raise ValueError('Translation catalogue root must be an object')
        except (OSError, ValueError, TypeError):
            app.logger.exception('Could not load the internal English translation catalogue')
            catalogue = {}

        authored = catalogue.get(str(pid), {})
        if not isinstance(authored, dict):
            authored = {}

        # Prefer reviewed translations, then translate missing fields from source data.
        field_aliases = {
            'title': ('title',), 'statement': ('statement',),
            'input_format': ('input_format', 'input_desc'),
            'output_format': ('output_format', 'output_desc'),
            'input_desc': ('input_desc', 'input_format'),
            'output_desc': ('output_desc', 'output_format'),
            'explanation': ('explanation',), 'note': ('note',), 'notes': ('notes',),
            'constraints': ('constraints',), 'category': ('category',),
            'difficulty': ('difficulty',), 'author': ('author',),
            'created_by': ('created_by',)
        }
        source_aliases = {
            'input_format': ('input_format', 'input_desc'),
            'output_format': ('output_format', 'output_desc'),
            'input_desc': ('input_desc', 'input_format'),
            'output_desc': ('output_desc', 'output_format')
        }
        result = {}
        machine_fields = set()
        for field, aliases in field_aliases.items():
            value = next((
                authored.get(alias) for alias in aliases
                if isinstance(authored.get(alias), str) and authored.get(alias).strip()
            ), '')
            if not value:
                source_value = next((
                    p.get(alias) for alias in source_aliases.get(field, (field,))
                    if isinstance(p.get(alias), str) and p.get(alias).strip()
                ), '')
                value = translate_to_english(source_value) if source_value else ''
                if value:
                    machine_fields.add(field)
            result[field] = value

        result['title'] = result['title'] or 'English translation unavailable'
        result['statement'] = (
            result['statement']
            or 'The English statement for this problem has not been added yet.'
        )
        result['input_format'] = (
            result['input_format']
            or 'The English input description is not available yet.'
        )
        result['output_format'] = (
            result['output_format']
            or 'The English output description is not available yet.'
        )
        result['input_desc'] = result['input_desc'] or result['input_format']
        result['output_desc'] = result['output_desc'] or result['output_format']
        result['explanation'] = result['explanation'] or (
            'An English explanation is not available yet.'
        )
        result['category'] = result['category'] or 'Problem'
        result['difficulty'] = result['difficulty'] or 'Not specified'
        result['author'] = result['author'] or 'Not provided'
        result['created_by'] = result['created_by'] or 'Admin'
        result['note'] = result['note'] or ''
        result['notes'] = result['notes'] or ''
        result['constraints'] = result['constraints'] or ''

        translated_subtasks = authored.get('subtasks', [])
        translated_by_id = {
            str(item.get('id')): item
            for item in translated_subtasks
            if isinstance(item, dict) and item.get('id') is not None
        } if isinstance(translated_subtasks, list) else {}

        subtasks_complete = True
        result['subtasks'] = []
        for index, subtask in enumerate(p.get('subtasks', []), start=1):
            translated = translated_by_id.get(str(subtask.get('id')), {})
            name = translated.get('name')
            constraints = translated.get('constraints')
            if not isinstance(name, str) or not name.strip():
                name = translate_to_english(subtask.get('name', ''))
            if not isinstance(constraints, str) or not constraints.strip():
                constraints = translate_to_english(
                    subtask.get('constraints', subtask.get('condition', ''))
                )
            if not name:
                name = f'Subtask {index}'
                subtasks_complete = False
            if constraints is None:
                constraints = ''
                subtasks_complete = False
            result['subtasks'].append({
                'id': subtask.get('id', ''), 'name': name,
                'constraints': constraints, 'score': subtask.get('score', 0)
            })

        required_fields = ('title', 'statement', 'input_format', 'output_format')
        complete_core = all(
            isinstance(result.get(field), str) and result[field].strip()
            and 'not available' not in result[field].lower()
            and 'unavailable' not in result[field].lower()
            for field in required_fields
        ) and subtasks_complete
        result['translation_available'] = bool(complete_core)
        result['translation_source'] = (
            'internal+machine' if machine_fields else 'internal'
        )
        return jsonify(result)

    @app.post('/api/register')
    def register():
        d = request.get_json(silent=True) or {}
        username = str(d.get('username', '')).strip()
        password = str(d.get('password', ''))
        if not re.fullmatch(r'[A-Za-z0-9_]{3,24}', username):
            return jsonify(
                error='Tên đăng nhập 3-24 ký tự, chỉ gồm chữ, số, _.'
            ), 400
        if len(password) < 8:
            return jsonify(error='Mật khẩu tối thiểu 8 ký tự.'), 400
        if username in (
    app.config['ADMIN_USERNAME'],
    os.getenv('ADMIN2_USERNAME', '').strip()
):
            return jsonify(
                error='Tên đăng nhập này được dành riêng cho quản trị viên.'
            ), 409
        try:
            with connect(app.config['DATABASE_PATH']) as db:
                db.execute(
                    '''INSERT INTO users
                       (username, password_hash, is_admin, approved)
                       VALUES (?, ?, 0, 1)''',
                    (username, generate_password_hash(password))
                )
        except DB_INTEGRITY_ERRORS:
            return jsonify(error='Tên đăng nhập đã tồn tại.'), 409
        except Exception:
            app.logger.exception('Lỗi đăng ký tài khoản')
            return jsonify(error='Có lỗi khi đăng ký tài khoản.'), 500
        return jsonify(
            status='approved',
            message='Đăng ký thành công! Bạn có thể đăng nhập ngay.'
        ), 201

    @app.post('/api/login')
    def login():
        d = request.get_json(silent=True) or {}
        try:
            with connect(app.config['DATABASE_PATH']) as db:
                row = db.execute(
                    'SELECT * FROM users WHERE username=?',
                    (str(d.get('username', '')).strip(),)
                ).fetchone()
        except DB_UNAVAILABLE_ERRORS as exc:
            app.logger.error('DATABASE_UNAVAILABLE during login: %s', exc)
            return jsonify(
                error='Cơ sở dữ liệu đang bận hoặc tạm thời không kết nối được. Hãy thử lại sau ít giây.'
            ), 503
        if not row or not check_password_hash(
            row['password_hash'], str(d.get('password', ''))
        ):
            return jsonify(error='Sai tên đăng nhập hoặc mật khẩu.'), 401
        if not row['approved']:
            return jsonify(
                error='Tài khoản đang chờ quản trị viên duyệt.'
            ), 403
        session.clear()
        session.permanent = True
        session['user_id'] = row['id']
        return jsonify(
            id=row['id'],
            username=row['username'],
            is_admin=bool(row['is_admin']),
            approved=bool(row['approved'])
        )

    @app.post('/api/logout')
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.get('/api/me')
    def me():
        user = current_user()
        if not user:
            return jsonify(user=None)
        # current_user() đã lấy đủ dữ liệu hồ sơ trong một kết nối DB.
        return jsonify(user=user)

    @app.route('/api/saved-problems', methods=['GET', 'POST'])
    def saved_problems_api():
        with connect(app.config['DATABASE_PATH']) as db:
            user = current_user(db=db)
            if not user:
                return jsonify(error='Cần đăng nhập để đồng bộ bài đã lưu.'), 401

            if request.method == 'GET':
                rows = db.execute(
                    '''SELECT problem_id FROM saved_problems
                       WHERE user_id=?
                       ORDER BY created_at DESC, problem_id''',
                    (user['id'],)
                ).fetchall()
                return jsonify(problem_ids=[row['problem_id'] for row in rows])

            data = request.get_json(silent=True) or {}
            raw_ids = data.get('problem_ids')
            if raw_ids is None and data.get('problem_id') is not None:
                raw_ids = [data.get('problem_id')]
            if not isinstance(raw_ids, list) or len(raw_ids) > 1000:
                return jsonify(error='Danh sách bài đã lưu không hợp lệ.'), 400

            problem_ids = list(dict.fromkeys(
                str(value).strip() for value in raw_ids
                if isinstance(value, (str, int)) and str(value).strip()
            ))
            known_ids = {str(problem.get('id')) for problem in problems()}
            invalid_ids = [pid for pid in problem_ids if pid not in known_ids]
            if invalid_ids:
                return jsonify(error='Có mã bài không tồn tại.'), 400

            saved = data.get('saved', True)
            if not isinstance(saved, bool):
                return jsonify(error='Trạng thái lưu không hợp lệ.'), 400

            if saved:
                db.executemany(
                    '''INSERT INTO saved_problems (user_id, problem_id)
                       VALUES (?, ?)
                       ON CONFLICT(user_id, problem_id) DO NOTHING''',
                    [(user['id'], pid) for pid in problem_ids]
                )
            elif problem_ids:
                db.executemany(
                    'DELETE FROM saved_problems WHERE user_id=? AND problem_id=?',
                    [(user['id'], pid) for pid in problem_ids]
                )

            rows = db.execute(
                '''SELECT problem_id FROM saved_problems
                   WHERE user_id=?
                   ORDER BY created_at DESC, problem_id''',
                (user['id'],)
            ).fetchall()
            return jsonify(
                ok=True,
                problem_ids=[row['problem_id'] for row in rows]
            )


    @app.route('/profile', methods=['GET'])
    def profile_page():
        if not current_user():
            return redirect(url_for(
                'login_page',
                next=request.full_path.rstrip('?')
            ))
        return render_template('profile.html')
   
    
    
    
    @app.get('/submissions')
    def submissions_page():
        user = current_user()
        if not user:
            return redirect(url_for(
                'login_page',
                next=request.full_path.rstrip('?')
            ))

        # Mở trang Các bài nộp mặc định phải xem toàn bộ bài của học sinh.
        # Lịch sử cá nhân chỉ được mở khi người dùng chọn rõ tab tương ứng.
        scope = request.args.get('scope', 'all')
        problem_id = request.args.get('problem_id', '').strip()
        contest_id = request.args.get('contest_id', type=int)

        if scope not in ('all', 'mine', 'history'):
            scope = 'all'

        if scope == 'mine' and not problem_id:
            scope = 'history'

        return render_template(
            'submissions.html',
            scope=scope,
            problem_id=problem_id,
            contest_id=contest_id
        )

   
    @app.get('/submission/<int:submission_id>')
    def submission_page(submission_id):
        user = current_user()
        if not user:
            return redirect(url_for(
                'login_page',
                next=request.full_path.rstrip('?')
            ))

        with connect(app.config['DATABASE_PATH']) as db:
            row = db.execute(
                'SELECT id, user_id FROM submissions WHERE id=?',
                (submission_id,)
            ).fetchone()

        if not row:
            return render_template('not_found.html'), 404

        if row['user_id'] != user['id'] and not user['is_admin']:
            with connect(app.config['DATABASE_PATH']) as db:
                submission = db.execute(
                    'SELECT problem_id, contest_id FROM submissions WHERE id=?',
                    (submission_id,)
                ).fetchone()

                if submission['contest_id'] is None:
                    full = db.execute(
                        '''SELECT 1 FROM submissions
                           WHERE user_id=? AND problem_id=?
                             AND contest_id IS NULL
                             AND max_score > 0 AND score >= max_score
                           LIMIT 1''',
                        (user['id'], submission['problem_id'])
                    ).fetchone()
                else:
                    full = db.execute(
                        '''SELECT 1 FROM submissions
                           WHERE user_id=? AND problem_id=?
                             AND contest_id=?
                             AND max_score > 0 AND score >= max_score
                           LIMIT 1''',
                        (
                            user['id'],
                            submission['problem_id'],
                            submission['contest_id']
                        )
                    ).fetchone()

            if not full:
                return render_template('not_found.html'), 403

        return render_template(
            'submission_detail.html',
            submission_id=submission_id
        )

    @app.get('/leaderboard')
    def leaderboard_page():
        return render_template('leaderboard.html')


    @app.get('/about')
    def about_page():
        return render_template('about.html')



    @app.get('/admin')
    def admin_page():
        user = current_user()
        if not user or not user['is_admin']:
            return render_template('not_found.html'), 403
        return render_template('admin.html')

    @app.put('/api/profile')
    def update_profile():
        user = current_user()
        if not user:
            return jsonify(error='Cần đăng nhập.'), 401
        d = request.get_json(silent=True) or {}
        bio = str(d.get('bio', '')).strip()
        color = str(d.get('avatar_color', '#7c3aed'))
        if len(bio) > 240:
            return jsonify(error='Giới thiệu tối đa 240 ký tự.'), 400
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
            return jsonify(error='Mã màu avatar không hợp lệ.'), 400
        with connect(app.config['DATABASE_PATH']) as db:
            db.execute(
                'UPDATE users SET bio=?, avatar_color=? WHERE id=?',
                (bio, color, user['id'])
            )
        with current_user_cache_lock:
            current_user_cache.pop(user['id'], None)
        return jsonify(ok=True, bio=bio, avatar_color=color)

    @app.get('/api/submissions')
    def submission_history():
        scope = request.args.get('scope', 'history')
        problem_id = request.args.get('problem_id', '').strip()
        contest_id = request.args.get('contest_id', type=int)

        if scope not in ('all', 'mine', 'history'):
            scope = 'history'

        with connect(app.config['DATABASE_PATH']) as db:
            user = current_user(db=db)
            if not user:
                return jsonify(error='Cần đăng nhập.'), 401

            if scope == 'all':
                # Mọi tài khoản đã đăng nhập đều xem được danh sách bài nộp
                # của tất cả học sinh đã được duyệt. Quyền xem mã nguồn vẫn
                # được kiểm tra riêng: chính chủ, admin hoặc đã FULL bài đó.
                sql = '''
                    SELECT s.id, s.user_id, u.username,
                           s.problem_id, s.language_id, s.verdict,
                           s.score, s.max_score,
                           s.created_at, s.contest_id
                    FROM submissions s
                    JOIN users u ON u.id = s.user_id
                    WHERE u.approved = 1
                '''
                params = []
                if problem_id:
                    sql += ' AND s.problem_id = ?'
                    params.append(problem_id)
                # Không chọn contest cụ thể thì hiển thị cả bài luyện tập
                # (contest_id NULL) lẫn bài nộp trong mọi kỳ thi.
                if contest_id is not None:
                    sql += ' AND s.contest_id = ?'
                    params.append(contest_id)
            else:
                sql = '''
                    SELECT s.id, s.user_id, ? AS username,
                           s.problem_id, s.language_id, s.verdict,
                           s.score, s.max_score,
                           s.created_at, s.contest_id
                    FROM submissions s
                    WHERE s.user_id = ?
                '''
                params = [user['username'], user['id']]

                if scope == 'mine' and problem_id:
                    sql += ' AND s.problem_id = ?'
                    params.append(problem_id)
                    if contest_id is None:
                        sql += ' AND s.contest_id IS NULL'
                    else:
                        sql += ' AND s.contest_id = ?'
                        params.append(contest_id)

            # Keyset pagination keeps later pages fast even when the history
            # contains many thousands of submissions. Legacy callers retain
            # the original array response and limit behavior.
            paged = request.args.get('paged') == '1'
            try:
                limit = int(request.args.get('limit', 50 if paged else 500))
            except (TypeError, ValueError):
                limit = 50 if paged else 500
            limit = max(1, min(limit, 100 if paged else 500))

            before_id = request.args.get('before_id', type=int) if paged else None
            if before_id is not None:
                if before_id <= 0:
                    return jsonify(error='Con trỏ phân trang không hợp lệ.'), 400
                sql += ' AND s.id < ?'
                params.append(before_id)

            sql += ' ORDER BY s.id DESC LIMIT ?'
            rows = db.execute(
                sql, params + [limit + 1 if paged else limit]
            ).fetchall()

        has_more = paged and len(rows) > limit
        if has_more:
            rows = rows[:limit]

        result = []
        for row in rows:
            item = dict(row)
            item['is_mine'] = item['user_id'] == user['id']
            result.append(item)

        response = jsonify(result)
        if paged:
            response.headers['X-Has-More'] = '1' if has_more else '0'
            response.headers['X-Next-Cursor'] = (
                str(rows[-1]['id']) if rows else ''
            )
            response.headers['Cache-Control'] = 'private, no-store'
        return response


    
    @app.get('/api/submissions/<int:submission_id>/code')
    def submission_code(submission_id):
        user = current_user()
        if not user:
            return jsonify(error='Cần đăng nhập.'), 401

        with connect(app.config['DATABASE_PATH']) as db:
            row = db.execute(
                '''SELECT id, user_id, problem_id, source_code,
                          verdict, score, max_score, contest_id
                   FROM submissions
                   WHERE id=?''',
                (submission_id,)
            ).fetchone()

            if not row:
                return jsonify(error='Không tìm thấy bài nộp.'), 404

            # Code của chính mình luôn xem được.
            is_mine = row['user_id'] == user['id']

            # Admin được xem tất cả mã nguồn.
            is_admin = bool(user['is_admin'])

            # Người khác chỉ xem được nếu đã FULL cùng bài,
            # trong cùng contest hoặc cùng ngoài contest.
            if not is_mine and not is_admin:
                if row['contest_id'] is None:
                    full = db.execute(
                        '''SELECT 1
                           FROM submissions
                           WHERE user_id=?
                             AND problem_id=?
                             AND max_score > 0
                             AND score >= max_score
                             AND contest_id IS NULL
                           LIMIT 1''',
                        (user['id'], row['problem_id'])
                    ).fetchone()
                else:
                    full = db.execute(
                        '''SELECT 1
                           FROM submissions
                           WHERE user_id=?
                             AND problem_id=?
                             AND max_score > 0
                             AND score >= max_score
                             AND contest_id=?
                           LIMIT 1''',
                        (
                            user['id'],
                            row['problem_id'],
                            row['contest_id']
                        )
                    ).fetchone()

                if not full:
                    return jsonify(
                        error='Bạn cần FULL bài này để xem code của người khác.'
                    ), 403

            return jsonify({
                'id': row['id'],
                'problem_id': row['problem_id'],
                'source_code': row['source_code']
            })

    
    @app.get('/api/submissions/<int:submission_id>/status')
    def submission_status(submission_id):
        user = current_user()
        if not user:
            return jsonify(error='Cần đăng nhập.'), 401

        with connect(app.config['DATABASE_PATH']) as db:
            row = db.execute(
                '''SELECT id, user_id, problem_id, language_id,
                          verdict, score, max_score, details_json,
                          created_at, contest_id, problem_json
                   FROM submissions
                   WHERE id=?''',
                (submission_id,)
            ).fetchone()

            if not row:
                return jsonify(error='Không tìm thấy bài nộp.'), 404

            is_mine = row['user_id'] == user['id']
            is_admin = bool(user['is_admin'])

            # Bài của mình và admin: luôn được xem.
            # Người khác: phải FULL cùng bài, cùng contest.
            if not is_mine and not is_admin:
                if row['contest_id'] is None:
                    full = db.execute(
                        '''SELECT 1
                           FROM submissions
                           WHERE user_id=?
                             AND problem_id=?
                             AND contest_id IS NULL
                             AND max_score > 0
                             AND score >= max_score
                           LIMIT 1''',
                        (user['id'], row['problem_id'])
                    ).fetchone()
                else:
                    full = db.execute(
                        '''SELECT 1
                           FROM submissions
                           WHERE user_id=?
                             AND problem_id=?
                             AND contest_id=?
                             AND max_score > 0
                             AND score >= max_score
                           LIMIT 1''',
                        (
                            user['id'],
                            row['problem_id'],
                            row['contest_id']
                        )
                    ).fetchone()

                if not full:
                    return jsonify(
                        error='Bạn cần FULL bài này để xem chi tiết bài nộp của người khác.'
                    ), 403

        result = dict(row)
        # Return points as floating-point numbers so decimal scores survive
        # database adapters and JSON serialization unchanged.
        result['score'] = float(result.get('score') or 0)
        result['max_score'] = float(result.get('max_score') or 0)
        result['details'] = json.loads(
            result.pop('details_json') or '[]'
        )
        problem_snapshot = result.pop('problem_json', None)
        result.pop('user_id', None)
        result['is_mine'] = is_mine

        result['progress_completed'] = sum(
            1
            for subtask in result['details']
            if isinstance(subtask, dict)
            for test in (subtask.get('tests') or [])
            if isinstance(test, dict)
            and test.get('status') not in (
                'In Queue', 'Processing', 'Queued', 'Starting'
            )
        )
        result['progress_total'] = sum(
            len(subtask.get('tests') or [])
            for subtask in result['details']
            if isinstance(subtask, dict)
        )
        if result['progress_total'] == 0 and problem_snapshot:
            try:
                snapshot = (
                    problem_snapshot
                    if isinstance(problem_snapshot, dict)
                    else json.loads(problem_snapshot)
                )
                result['progress_total'] = sum(
                    len(subtask.get('tests') or [])
                    for subtask in snapshot.get('subtasks', [])
                    if isinstance(subtask, dict)
                )
            except (TypeError, ValueError):
                pass
        result['progress_percent'] = (
            round(100 * result['progress_completed'] / result['progress_total'])
            if result['progress_total'] else 0
        )
        result['progress_phase'] = (
            'queued' if result['verdict'] in ('Queued', 'Starting')
            else 'judging' if result['verdict'] == 'Processing'
            else 'finished'
        )

        return jsonify(result)


    @app.get('/api/my-library-progress')
    def my_library_progress():
        user = current_user()
        if not user:
            return jsonify(error='Cần đăng nhập để xem tiến độ.'), 401

        with connect(app.config['DATABASE_PATH']) as db:
            # Dùng điểm cao nhất của mọi lần nộp, không dùng lần nộp cuối.
            # Nếu bài từng đạt Accepted hoặc đủ điểm tối đa thì giữ trạng thái đã làm.
            rows = db.execute(
                '''SELECT contest_id, problem_id,
                          MAX(score) AS best_score,
                          MAX(max_score) AS max_score,
                          MAX(CASE
                              WHEN verdict='Accepted' OR
                                   (max_score > 0 AND score >= max_score)
                              THEN 1 ELSE 0
                          END) AS solved
                   FROM submissions
                   WHERE user_id=? AND contest_id IS NOT NULL
                   GROUP BY contest_id, problem_id''',
                (user['id'],)
            ).fetchall()

        return jsonify([
            {
                'contest_id': int(row['contest_id']),
                'problem_id': str(row['problem_id']),
                'best_score': float(row['best_score'] or 0),
                'max_score': float(row['max_score'] or 0),
                'solved': bool(row['solved'])
            }
            for row in rows
        ])

    @app.get('/api/my-progress')
    def my_progress():
        user = current_user()
        if not user:
            return jsonify(error='Đăng nhập để xem tiến độ luyện tập.'), 401

        bank = problems()

        # Kiểm tra cache trước khi mượn kết nối PostgreSQL.
        # Trang chủ có thể gọi API này nhiều lần khi người dùng chuyển trang.
        now = time.monotonic()
        with progress_cache_lock:
            cached = progress_cache.get(user['id'])
            if (
                cached and now - cached['time'] < 3
                and request.args.get('fresh') != '1'
            ):
                response = jsonify(cached['data'])
                response.headers['Cache-Control'] = 'private, no-store'
                return response

        with connect(app.config['DATABASE_PATH']) as db:
            # Lấy tiến độ trực tiếp từ lịch sử submissions để không phụ thuộc
            # vào bảng solves (bảng tổng hợp có thể thiếu dữ liệu cũ).
            rows = db.execute(
                '''SELECT problem_id,
                          MAX(score) AS best_score,
                          MAX(CASE WHEN verdict='Accepted' THEN 1 ELSE 0 END) AS accepted
                   FROM submissions
                   WHERE user_id=? AND contest_id IS NULL
                     AND verdict NOT IN ('Queued', 'Processing', 'Judge Unavailable')
                   GROUP BY problem_id
                   ORDER BY problem_id''',
                (user['id'],)
            ).fetchall()

        maximum_scores = {
            str(p.get('id')): float(p.get('total_score') or 0)
            for p in bank
        }
        progress = []
        for row in rows:
            pid = str(row['problem_id'])
            score = float(row['best_score'] or 0)
            maximum = maximum_scores.get(pid, 0)
            solved = bool(row['accepted']) or (
                maximum > 0 and score >= maximum
            )
            progress.append({
                'problem_id': pid,
                'best_score': score,
                'max_score': maximum,
                'solved': solved
            })

        solved_count = sum(1 for item in progress if item['solved'])
        payload = {
            'username': user['username'],
            'solved': solved_count,
            'attempted': len(progress),
            'total': len(bank),
            'problems': progress
        }
        with progress_cache_lock:
            progress_cache[user['id']] = {
                'time': time.monotonic(),
                'data': payload
            }
            # Không để cache phình vô hạn khi có nhiều tài khoản.
            if len(progress_cache) > 500:
                oldest = sorted(
                    progress_cache.items(),
                    key=lambda item: item[1]['time']
                )[:100]
                for uid, _ in oldest:
                    progress_cache.pop(uid, None)

        response = jsonify(payload)
        response.headers['Cache-Control'] = 'private, max-age=2'
        return response


    @app.get('/api/my-analytics')
    def my_analytics():
        user = current_user()
        if not user:
            return jsonify(error='Cần đăng nhập.'), 401

        cache_key = (
            str(app.config['DATABASE_PATH']),
            int(user['id'])
        )
        now = time.monotonic()
        if request.args.get('fresh') != '1':
            with _ANALYTICS_CACHE_LOCK:
                cached = _ANALYTICS_CACHE.get(cache_key)
                if cached and now - cached['time'] < _ANALYTICS_CACHE_TTL:
                    response = jsonify(cached['data'])
                    response.headers['Cache-Control'] = 'private, no-store'
                    return response

        bank = problems()
        problem_by_id = {str(p.get('id')): p for p in bank}

        with connect(app.config['DATABASE_PATH']) as db:
            solve_rows = db.execute(
                '''SELECT problem_id, best_score
                   FROM solves
                   WHERE user_id=?''',
                (user['id'],)
            ).fetchall()
            submission_rows = db.execute(
                '''SELECT created_at, verdict, score, max_score
                   FROM submissions
                   WHERE user_id=?
                   ORDER BY id DESC
                   LIMIT 500''',
                (user['id'],)
            ).fetchall()
            activity_days = db.execute(
                '''SELECT DISTINCT SUBSTR(CAST(created_at AS TEXT), 1, 10) AS activity_day
                   FROM submissions
                   WHERE user_id=? AND created_at IS NOT NULL
                   ORDER BY activity_day DESC
                   LIMIT 3660''',
                (user['id'],)
            ).fetchall()

        solved_by_category = {}
        attempted_by_category = {}
        solved_by_tag = {}
        solved_ids = set()
        attempted_ids = set()

        for row in solve_rows:
            pid = str(row['problem_id'])
            problem = problem_by_id.get(pid)
            if not problem:
                continue
            attempted_ids.add(pid)
            maximum = float(problem.get('total_score') or 0)
            score = float(row['best_score'] or 0)
            category = str(problem.get('category') or 'Khác')
            attempted_by_category[category] = attempted_by_category.get(category, 0) + 1
            if maximum > 0 and score >= maximum:
                solved_ids.add(pid)
                solved_by_category[category] = solved_by_category.get(category, 0) + 1
                for tag in problem.get('tags', []):
                    if tag in {'Tính toán', 'Tính tổng', 'Tính tích', 'Duyệt đoạn'}:
                        continue
                    tag = {'Số học cơ bản': 'Số học', 'Rẽ nhánh': 'Điều kiện',
                           'Max': 'Tìm giá trị lớn nhất'}.get(tag, tag)
                    solved_by_tag[tag] = solved_by_tag.get(tag, 0) + 1

        today = datetime.now().date()
        active_dates = set()
        for row in activity_days:
            raw_day = str(row['activity_day'] or '')
            try:
                active_dates.add(datetime.strptime(raw_day[:10], '%Y-%m-%d').date())
            except ValueError:
                continue

        current_streak = 0
        streak_day = today if today in active_dates else today - timedelta(days=1)
        while streak_day in active_dates:
            current_streak += 1
            streak_day -= timedelta(days=1)

        longest_streak = 0
        running_streak = 0
        previous_day = None
        for activity_day in sorted(active_dates):
            if previous_day is not None and activity_day == previous_day + timedelta(days=1):
                running_streak += 1
            else:
                running_streak = 1
            longest_streak = max(longest_streak, running_streak)
            previous_day = activity_day

        daily = {}
        for offset in range(13, -1, -1):
            day = (today - timedelta(days=offset)).isoformat()
            daily[day] = 0

        verdict_counts = {}
        for row in submission_rows:
            verdict = str(row['verdict'] or 'Khác')
            verdict_counts[verdict] = verdict_counts.get(verdict, 0) + 1
            raw_date = str(row['created_at'] or '')[:10]
            if raw_date in daily:
                daily[raw_date] += 1

        category_rows = []
        for category, attempted in attempted_by_category.items():
            category_rows.append({
                'category': category,
                'attempted': attempted,
                'solved': solved_by_category.get(category, 0)
            })
        category_rows.sort(key=lambda item: (-item['solved'], item['category']))

        tag_rows = [
            {'tag': tag, 'solved': count}
            for tag, count in sorted(solved_by_tag.items(), key=lambda item: (-item[1], item[0]))
        ][:10]

        # Huy hiệu được tính trực tiếp từ dữ liệu hiện có, không cần thêm bảng
        # hoặc thay đổi cấu trúc database.
        solved_total = len(solved_ids)
        submission_total = len(submission_rows)
        solved_categories = sum(1 for count in solved_by_category.values() if count > 0)
        achievements = [
            {
                'id': 'first-full', 'icon': '🎯', 'name': 'FULL đầu tiên',
                'description': 'Hoàn thành bài tập đầu tiên.',
                'target': 1, 'progress': min(solved_total, 1)
            },
            {
                'id': 'solver-10', 'icon': '⭐', 'name': 'Thợ săn FULL',
                'description': 'Hoàn thành 10 bài tập.',
                'target': 10, 'progress': min(solved_total, 10)
            },
            {
                'id': 'solver-25', 'icon': '🏅', 'name': 'Cao thủ thuật toán',
                'description': 'Hoàn thành 25 bài tập.',
                'target': 25, 'progress': min(solved_total, 25)
            },
            {
                'id': 'solver-50', 'icon': '🏆', 'name': 'Chinh phục 50 bài',
                'description': 'Hoàn thành 50 bài tập.',
                'target': 50, 'progress': min(solved_total, 50)
            },
            {
                'id': 'submit-50', 'icon': '⌨️', 'name': 'Kiên trì luyện tập',
                'description': 'Có 50 lượt nộp bài.',
                'target': 50, 'progress': min(submission_total, 50)
            },
            {
                'id': 'multi-topic', 'icon': '🧭', 'name': 'Nhà thám hiểm',
                'description': 'FULL bài ở ít nhất 3 chủ đề.',
                'target': 3, 'progress': min(solved_categories, 3)
            }
        ]
        for achievement in achievements:
            achievement['unlocked'] = achievement['progress'] >= achievement['target']

        payload = {
            'total_solved': len(solved_ids),
            'total_attempted': len(attempted_ids),
            'total_submissions': len(submission_rows),
            'current_streak': current_streak,
            'longest_streak': longest_streak,
            'active_days': len(active_dates),
            'full_rate': round(100 * len(solved_ids) / len(attempted_ids), 1) if attempted_ids else 0,
            'categories': category_rows,
            'tags': tag_rows,
            'achievements': achievements,
            'daily': [{'date': day, 'count': count} for day, count in daily.items()],
            'verdicts': [
                {'verdict': verdict, 'count': count}
                for verdict, count in sorted(
                    verdict_counts.items(), key=lambda item: -item[1]
                )
            ]
        }
        with _ANALYTICS_CACHE_LOCK:
            _ANALYTICS_CACHE[cache_key] = {
                'time': time.monotonic(),
                'data': payload
            }
            if len(_ANALYTICS_CACHE) > 500:
                oldest = sorted(
                    _ANALYTICS_CACHE.items(),
                    key=lambda item: item[1]['time']
                )[:100]
                for key, _ in oldest:
                    _ANALYTICS_CACHE.pop(key, None)

        response = jsonify(payload)
        response.headers['Cache-Control'] = 'private, no-store'
        return response


    @app.get('/api/leaderboard')
    def leaderboard():
        now = time.monotonic()
        with leaderboard_cache_lock:
            cached = leaderboard_cache['rows']
            if cached is not None and now - leaderboard_cache['time'] < 5:
                response = jsonify(cached)
                response.headers['Cache-Control'] = 'public, max-age=3'
                return response

        # Dùng điểm tối đa trong ngân hàng đề để phân biệt bài FULL với
        # bài mới được một phần điểm; không cần thay đổi cấu trúc database.
        problem_scores = {
            str(problem.get('id')): float(problem.get('total_score') or 0)
            for problem in problems()
        }

        with connect(app.config['DATABASE_PATH']) as db:
            rows = db.execute(
                '''SELECT u.id AS user_id, u.username,
                          s.problem_id, s.best_score
                   FROM users u
                   LEFT JOIN solves s ON s.user_id=u.id
                   WHERE u.approved=1
                   ORDER BY u.id, s.problem_id'''
            ).fetchall()

        standings = {}
        for row in rows:
            user_id = row['user_id']
            item = standings.setdefault(user_id, {
                'username': row['username'],
                'score': 0,
                'solved': 0,
                'attempted': 0
            })

            if row['problem_id'] is None:
                continue

            best_score = float(row['best_score'] or 0)
            item['score'] += best_score
            item['attempted'] += 1

            maximum = problem_scores.get(str(row['problem_id']), 0)
            if maximum > 0 and best_score >= maximum:
                item['solved'] += 1

        result = list(standings.values())
        result.sort(
            key=lambda item: (
                -item['score'],
                -item['solved'],
                item['username'].casefold()
            )
        )

        result = result[:100]
        for index, item in enumerate(result, start=1):
            item['rank'] = index
            if item['solved'] >= 50:
                item['highlight'] = '🏆 Chinh phục 50+ FULL'
            elif item['solved'] >= 25:
                item['highlight'] = '🏅 Cao thủ 25+ FULL'
            elif item['solved'] >= 10:
                item['highlight'] = '⭐ Thợ săn 10+ FULL'
            elif item['solved'] >= 1:
                item['highlight'] = '🎯 Đã có FULL'
            elif item['attempted'] > 0:
                item['highlight'] = '🚀 Đang chinh phục'
            else:
                item['highlight'] = '🌱 Bắt đầu hành trình'
            # Giữ nguyên điểm thực tế, không làm tròn khi trả API bảng xếp hạng.

        with leaderboard_cache_lock:
            leaderboard_cache['time'] = time.monotonic()
            leaderboard_cache['rows'] = result

        response = jsonify(result)
        response.headers['Cache-Control'] = 'public, max-age=3'
        return response

    @app.post('/api/run')
    def run_code():
        user = current_user()
        if not user:
            return jsonify(error='Đăng nhập để chạy thử mã nguồn.'), 401

        data = request.get_json(silent=True) or {}
        problem_id = str(data.get('problem_id', '')).strip()
        source_code = data.get('source_code')
        stdin = data.get('stdin', '')
        raw_language = data.get('language_id', 54)
        raw_contest_id = data.get('contest_id')

        if not problem_id:
            return jsonify(error='Thiếu mã bài tập.'), 400
        if not isinstance(source_code, str) or not source_code.strip() or len(source_code) > 100000:
            return jsonify(error='Mã nguồn trống hoặc vượt 100 KB.'), 400
        if not isinstance(stdin, str) or len(stdin) > 50000:
            return jsonify(error='Dữ liệu đầu vào vượt quá 50 KB hoặc không hợp lệ.'), 400
        try:
            language = int(raw_language)
        except (TypeError, ValueError):
            return jsonify(error='Ngôn ngữ lập trình không hợp lệ.'), 400
        if language not in (54, 71):
            return jsonify(error='Chỉ hỗ trợ C++ và Python 3.'), 400

        if raw_contest_id not in (None, ''):
            try:
                contest_id = int(raw_contest_id)
            except (TypeError, ValueError):
                return jsonify(error='Mã cuộc thi không hợp lệ.'), 400
            contest = get_contest_data(
                contest_id,
                allow_hidden=bool(user.get('is_admin'))
            )
            if not contest:
                return jsonify(error='Không tìm thấy cuộc thi.'), 404
            item = next(
                (item for item in contest.get('problems', [])
                 if str(item.get('id')) == problem_id),
                None
            )
            if not item:
                return jsonify(error='Bài này không thuộc cuộc thi.'), 403
            bank_item = next(
                (item for item in problems() if str(item.get('id')) == problem_id),
                None
            )
            problem = dict(bank_item or {})
            problem.update(item)
        else:
            problem = next(
                (item for item in problems() if str(item.get('id')) == problem_id),
                None
            )

        if not problem:
            return jsonify(error='Không tìm thấy bài tập.'), 404

        now = time.monotonic()
        with sample_run_lock:
            recent = [
                stamp for stamp in sample_run_usage.get(user['id'], [])
                if now - stamp < 60
            ]
            if len(recent) >= 5:
                return jsonify(
                    error='Bạn đã chạy thử 5 lần trong 1 phút. Vui lòng chờ một chút.'
                ), 429
            recent.append(now)
            sample_run_usage[user['id']] = recent

        code_to_run, freopen_error = _prepare_freopen_source(
            problem, source_code, language
        )
        if freopen_error:
            return jsonify(error=freopen_error), 400

        try:
            judge = Judge0(
                app.config['JUDGE0_URL'],
                app.config.get('JUDGE0_API_KEY', '')
            )
            result = judge.run(
                code_to_run,
                language,
                stdin,
                None,
                time_limit=2.0,
                memory_limit=128000,
                max_wait_seconds=20
            )
        except JudgeError as exc:
            app.logger.warning('Sample run Judge0 error: %s', exc)
            return jsonify(error='Không thể kết nối hệ thống chạy thử. Vui lòng thử lại.'), 502
        except Exception:
            app.logger.exception('Unexpected sample run error')
            return jsonify(error='Đã xảy ra lỗi khi chạy thử mã nguồn.'), 502

        return jsonify(
            status=result.get('status', 'Unknown'),
            stdout=result.get('stdout') or '',
            stderr=result.get('stderr') or '',
            compile_output=result.get('compile_output') or '',
            message=result.get('message') or '',
            time=result.get('time'),
            memory=result.get('memory')
        )

    @app.post('/api/submit')
    def submit():
        user = current_user()
        if not user:
            return jsonify(error='Đăng nhập trước khi nộp bài.'), 401
        d = request.get_json(silent=True) or {}
        pid = str(d.get('problem_id', ''))
        code = d.get('source_code', '')
        language = d.get('language_id', 54)
        p = next(
            (x for x in problems() if str(x.get('id')) == pid),
            None
        )
        if not p:
            return jsonify(error='Không tìm thấy bài.'), 404
        if not isinstance(code, str) or not code.strip() or len(code) > 100000:
            return jsonify(error='Mã nguồn trống hoặc vượt 100 KB.'), 400
        try:
            language = int(language)
        except (ValueError, TypeError):
            return jsonify(error='language_id không hợp lệ.'), 400
        try:
            job_id, submission_id = enqueue(
                app, user['id'], p, code, language
            )
        except QueueFullError as exc:
            return jsonify(error=str(exc)), 429
        return jsonify(
            submission_id=submission_id,
            job_id=job_id,
            status='Queued',
            message='Đã nhận bài. Đang chấm...'
        ), 202

    # ==================== CONTEST PAGES ====================

    @app.get('/contests')
    def contests_page():
        return render_template('contests.html')

    @app.get('/contests/<int:contest_id>')
    def contest_page(contest_id):
        return render_template('contest_detail.html', contest_id=contest_id)

    @app.get('/contests/<int:contest_id>/leaderboard')
    def contest_leaderboard_page(contest_id):
        return render_template(
            'contest_section.html',
            contest_id=contest_id,
            section='leaderboard'
        )

    @app.get('/contests/<int:contest_id>/submissions')
    def contest_submissions_page(contest_id):
        return render_template(
            'contest_section.html',
            contest_id=contest_id,
            section='submissions'
        )

    # ==================== CONTEST PUBLIC API ====================

    @app.get('/api/contests')
    def api_contests():
        user = current_user()
        is_admin = bool(user and user['is_admin'])
        cache_key = 'admin' if is_admin else 'public'
        now = time.monotonic()
        with contests_cache_lock:
            cached = contests_cache.get(cache_key)
            if cached and now - cached['time'] < 5:
                response = jsonify(cached['rows'])
                response.headers['Cache-Control'] = 'private, no-store'
                return response

        # Chỉ truy vấn DB nếu cache hết hạn hoặc chưa có dữ liệu.
        result = []
        contest_problem_map = {}
        with connect(app.config['DATABASE_PATH']) as db:
            if is_admin:
                rows = db.execute(
                    'SELECT * FROM contests ORDER BY start_time DESC, id DESC'
                ).fetchall()
            else:
                rows = db.execute(
                    '''SELECT * FROM contests WHERE is_visible=1
                       ORDER BY start_time DESC, id DESC'''
                ).fetchall()

            # Phải đọc danh sách bài thi khi kết nối DB vẫn còn mở.
            contest_ids = [int(row['id']) for row in rows]
            if contest_ids:
                placeholders = ','.join('?' for _ in contest_ids)
                problem_rows = db.execute(
                    f'''SELECT contest_id, problem_id, total_score
                        FROM contest_problems
                        WHERE contest_id IN ({placeholders})
                        ORDER BY position, problem_id''',
                    contest_ids
                ).fetchall()
                for problem_row in problem_rows:
                    contest_problem_map.setdefault(
                        int(problem_row['contest_id']), []
                    ).append({
                        'id': str(problem_row['problem_id']),
                        'total_score': float(problem_row['total_score'] or 0)
                    })

        for row in rows:
            item = dict(row)
            item['is_visible'] = bool(item['is_visible'])
            item['state'] = contest_state(item)
            # Summary data lets the exam library calculate each user's
            # cumulative score without making one API request per contest.
            item['problems'] = contest_problem_map.get(int(item['id']), [])
            result.append(item)

        with contests_cache_lock:
            contests_cache[cache_key] = {
                'time': time.monotonic(),
                'rows': result
            }
        response = jsonify(result)
        response.headers['Cache-Control'] = 'private, max-age=3'
        return response

    
    @app.get('/api/contests/<int:contest_id>')
    def api_contest_detail(contest_id):
        app.logger.info("API CONTEST DETAIL CALLED: %s", contest_id)

        user = current_user()
        item = get_contest_data(
            contest_id, bool(user and user['is_admin'])
        )

        if not item:
            return jsonify(error='Không tìm thấy cuộc thi.'), 404

        return jsonify(item)

        
    @app.get('/api/contests/<int:contest_id>/stats')
    def contest_statistics(contest_id):
        user = current_user()
        with connect(app.config['DATABASE_PATH']) as db:
            contest = db.execute(
                'SELECT id, is_visible FROM contests WHERE id=?',
                (contest_id,)
            ).fetchone()
            if not contest:
                return jsonify(error='Không tìm thấy cuộc thi.'), 404
            if not contest['is_visible'] and not (user and user['is_admin']):
                return jsonify(error='Không tìm thấy cuộc thi.'), 404

            contest_data = get_contest_data(
                contest_id, allow_hidden=bool(user and user['is_admin']), db=db
            )
            rows = db.execute(
                '''SELECT problem_id, verdict, COUNT(*) AS total
                   FROM submissions
                   WHERE contest_id=?
                   GROUP BY problem_id, verdict''',
                (contest_id,)
            ).fetchall()

        titles = {
            str(problem['id']): problem.get('title', str(problem['id']))
            for problem in (contest_data or {}).get('problems', [])
        }
        grouped = {}
        for row in rows:
            pid = str(row['problem_id'])
            item = grouped.setdefault(pid, {
                'problem_id': pid,
                'title': titles.get(pid, pid),
                'AC': 0, 'WA': 0, 'CE': 0, 'TLE': 0, 'ERR': 0,
                'total': 0
            })
            verdict = str(row['verdict'] or '').strip().upper()
            count = int(row['total'] or 0)
            if verdict in ('AC', 'ACCEPTED'):
                key = 'AC'
            elif verdict in ('WA', 'WRONG ANSWER'):
                key = 'WA'
            elif verdict in ('CE', 'COMPILATION ERROR'):
                key = 'CE'
            elif verdict in ('TLE', 'TIME LIMIT EXCEEDED', 'TIME LIMIT'):
                key = 'TLE'
            elif verdict in ('QUEUED', 'PROCESSING', 'PENDING', 'RUNNING'):
                key = 'ERR'
            elif verdict in ('RE', 'RTE', 'RUNTIME ERROR', 'ERR', 'ERROR', 'JUDGE UNAVAILABLE'):
                key = 'ERR'
            else:
                key = 'ERR'
            item[key] += count
            item['total'] += count

        result = list(grouped.values())
        result.sort(key=lambda item: next(
            (i for i, problem in enumerate((contest_data or {}).get('problems', []))
             if str(problem['id']) == item['problem_id']),
            10**9
        ))
        return jsonify({
            'problems': result,
            'total': sum(item['total'] for item in result)
        })

    @app.get('/api/contests/<int:contest_id>/leaderboard')
    def contest_leaderboard(contest_id):
        with connect(app.config['DATABASE_PATH']) as db:
            user = current_user(db=db)
            contest = db.execute(
                'SELECT id, is_visible, start_time FROM contests WHERE id=?',
                (contest_id,)
            ).fetchone()

            if not contest:
                return jsonify(error='Không tìm thấy cuộc thi.'), 404

            if not contest['is_visible'] and not (
                user and user['is_admin']
            ):
                return jsonify(error='Không tìm thấy cuộc thi.'), 404

            # Cache ngắn để cân bằng độ mới của bảng xếp hạng và tải DB.
            now = time.monotonic()
            with contest_leaderboard_cache_lock:
                cached = contest_leaderboard_cache.get(contest_id)
                if cached and now - cached['time'] < 2:
                    result = [dict(row) for row in cached['rows']]
                else:
                    result = None

            if result is None:
                # Tính điểm tốt nhất theo từng bài. Thời điểm giải được ghi nhận
                # ở lần đầu đạt Accepted hoặc đạt đủ điểm tối đa của bài.
                rows = db.execute(
                    '''WITH first_solve AS (
                           SELECT user_id, problem_id,
                                  MIN(created_at) AS accepted_at
                           FROM submissions
                           WHERE contest_id=?
                             AND (
                                 LOWER(TRIM(verdict)) IN ('accepted', 'ac')
                                 OR (max_score > 0 AND score >= max_score)
                             )
                           GROUP BY user_id, problem_id
                       )
                       SELECT s.user_id, s.problem_id,
                              MAX(COALESCE(s.score, 0)) AS best_score,
                              MAX(COALESCE(s.max_score, 0)) AS max_score,
                              fs.accepted_at,
                              MAX(s.created_at) AS last_submission_at,
                              SUM(CASE
                                  WHEN LOWER(TRIM(s.verdict)) IN (
                                      'wrong answer', 'wa',
                                      'time limit exceeded', 'tle',
                                      'runtime error', 'rte',
                                      'compilation error', 'ce',
                                      'memory limit exceeded', 'mle',
                                      'output limit exceeded', 'ole',
                                      'presentation error', 'pe'
                                  )
                                  AND (
                                      fs.accepted_at IS NULL
                                      OR s.created_at < fs.accepted_at
                                  )
                                  THEN 1 ELSE 0
                              END) AS wrong_before_ac
                       FROM submissions s
                       LEFT JOIN first_solve fs
                         ON fs.user_id=s.user_id
                        AND fs.problem_id=s.problem_id
                       WHERE s.contest_id=?
                         AND LOWER(TRIM(s.verdict)) NOT IN (
                             'queued', 'processing', 'judge unavailable'
                         )
                       GROUP BY s.user_id, s.problem_id, fs.accepted_at''',
                    (contest_id, contest_id)
                ).fetchall()

                start_time = datetime.fromisoformat(contest['start_time'])
                by_user = {}
                for row in rows:
                    uid = row['user_id']
                    item = by_user.setdefault(uid, {
                        'score': 0.0,
                        'solved': 0,
                        'penalty': 0,
                        'last_submission_at': None,
                        'problem_scores': {}
                    })
                    best_score = float(row['best_score'] or 0)
                    item['score'] += best_score
                    item['problem_scores'][str(row['problem_id'])] = best_score
                    accepted_at = row['accepted_at']
                    if accepted_at:
                        item['solved'] += 1
                        try:
                            accepted_time = datetime.fromisoformat(accepted_at)
                            elapsed_minutes = max(
                                0, int((accepted_time - start_time).total_seconds() // 60)
                            )
                        except (TypeError, ValueError, OverflowError):
                            elapsed_minutes = 0
                        item['penalty'] += (
                            elapsed_minutes + 20 * int(row['wrong_before_ac'] or 0)
                        )
                    latest = row['last_submission_at']
                    if latest and (
                        item['last_submission_at'] is None
                        or latest > item['last_submission_at']
                    ):
                        item['last_submission_at'] = latest

                users = db.execute(
                    '''SELECT id, username FROM users
                       WHERE approved=1
                       ORDER BY LOWER(username) ASC, username ASC'''
                ).fetchall()
                result = []
                for account in users:
                    stats = by_user.get(account['id'], {})
                    result.append({
                        'username': account['username'],
                        'score': stats.get('score', 0.0),
                        'solved': stats.get('solved', 0),
                        'penalty': stats.get('penalty', 0),
                        'last_submission_at': stats.get('last_submission_at'),
                        'problem_scores': stats.get('problem_scores', {})
                    })

                result.sort(key=lambda item: (
                    -item['score'], -item['solved'],
                    item['penalty'], item['username'].casefold()
                ))

                previous_key = None
                current_rank = 0
                for index, item in enumerate(result, start=1):
                    rank_key = (
                        item['score'], item['solved'], item['penalty']
                    )
                    if rank_key != previous_key:
                        current_rank = index
                        previous_key = rank_key
                    item['rank'] = current_rank

                with contest_leaderboard_cache_lock:
                    contest_leaderboard_cache[contest_id] = {
                        'time': time.monotonic(),
                        'rows': [dict(row) for row in result]
                    }

        response = jsonify(result)
        response.headers['Cache-Control'] = 'private, no-store'
        return response


    @app.get('/api/contests/<int:contest_id>/my-progress')
    def contest_my_progress(contest_id):
        with connect(app.config['DATABASE_PATH']) as db:
            user = current_user(db=db)
            if not user:
                return jsonify(error='Cần đăng nhập.'), 401

            contest = db.execute(
                'SELECT id, is_visible FROM contests WHERE id=?',
                (contest_id,)
            ).fetchone()
            if not contest or (
                not contest['is_visible'] and not user['is_admin']
            ):
                return jsonify(error='Không tìm thấy cuộc thi.'), 404

            # Tiến độ phải giữ điểm tốt nhất của mỗi bài, không lấy lần nộp cuối.
            # Một bài được xem là đã làm khi từng đạt Accepted hoặc đủ điểm tối đa.
            rows = db.execute(
                '''SELECT problem_id,
                          MAX(score) AS best_score,
                          MAX(max_score) AS max_score,
                          MAX(
                              CASE
                                  WHEN verdict='Accepted' OR score>=max_score
                                  THEN 1 ELSE 0
                              END
                          ) AS solved
                   FROM submissions
                   WHERE user_id=? AND contest_id=?
                   GROUP BY problem_id''',
                (user['id'], contest_id)
            ).fetchall()

        return jsonify([
            {
                'problem_id': str(row['problem_id']),
                'best_score': float(row['best_score'] or 0),
                'max_score': float(row['max_score'] or 0),
                'solved': bool(row['solved']),
                'verdict': 'Accepted' if row['solved'] else 'Not Accepted'
            }
            for row in rows
        ])

    # ==================== CONTEST SUBMISSIONS HISTORY ====================

    @app.get('/api/contests/<int:contest_id>/submissions')
    def contest_submissions_history(contest_id):
        with connect(app.config['DATABASE_PATH']) as db:
            user = current_user(db=db)

            if not user:
                return jsonify(error='Cần đăng nhập.'), 401

            contest = db.execute(
                'SELECT id, is_visible FROM contests WHERE id=?',
                (contest_id,)
            ).fetchone()

            if not contest:
                return jsonify(error='Không tìm thấy cuộc thi.'), 404

            if not contest['is_visible'] and not user['is_admin']:
                return jsonify(error='Không tìm thấy cuộc thi.'), 404

            rows = db.execute(
                '''SELECT s.id, s.user_id, u.username,
                          s.problem_id, s.language_id, s.verdict,
                          s.score, s.max_score, s.created_at,
                          s.contest_id
                   FROM submissions s
                   JOIN users u ON u.id = s.user_id
                   WHERE s.contest_id = ?
                     AND u.approved = 1
                   ORDER BY s.id DESC
                   LIMIT 500''',
                (contest_id,)
            ).fetchall()

            # Tái sử dụng cùng kết nối cho dữ liệu bài trong cuộc thi.
            contest_data = get_contest_data(
                contest_id,
                allow_hidden=bool(user['is_admin']),
                db=db
            )

        problem_titles = {}
        if contest_data:
            for p in contest_data['problems']:
                problem_titles[str(p['id'])] = p['title']

        result = []

        for row in rows:
            item = dict(row)
            item['is_mine'] = item['user_id'] == user['id']
            item['problem_title'] = problem_titles.get(
                str(item['problem_id']),
                str(item['problem_id'])
            )
            result.append(item)

        return jsonify(result)

    # ==================== CONTEST SUBMISSION ====================

    @app.post('/api/contests/<int:contest_id>/submit')
    def contest_submit(contest_id):
        user = current_user()
        if not user:
            return jsonify(error='Đăng nhập trước khi nộp bài.'), 401
        d = request.get_json(silent=True) or {}
        pid = str(d.get('problem_id', ''))
        code = d.get('source_code', '')
        language = d.get('language_id', 54)
        if not isinstance(code, str) or not code.strip() or len(code) > 100000:
            return jsonify(error='Mã nguồn trống hoặc vượt 100 KB.'), 400
        try:
            language = int(language)
        except (ValueError, TypeError):
            return jsonify(error='language_id không hợp lệ.'), 400
        with connect(app.config['DATABASE_PATH']) as db:
            contest = db.execute(
                'SELECT * FROM contests WHERE id=? AND is_visible=1',
                (contest_id,)
            ).fetchone()
            if not contest:
                return jsonify(error='Không tìm thấy cuộc thi.'), 404

            state = contest_state(contest)
            if state == 'upcoming':
                return jsonify(error='Cuộc thi chưa bắt đầu.'), 403
            if state == 'ended':
                return jsonify(error='Cuộc thi đã kết thúc.'), 403

            member = db.execute(
    '''SELECT total_score FROM contest_problems
       WHERE contest_id=? AND problem_id=?''',
    (contest_id, pid)
).fetchone()
        if not member:
            return jsonify(error='Bài này không thuộc cuộc thi.'), 403
       
        with connect(app.config['DATABASE_PATH']) as db:
            row = db.execute(
                '''SELECT * FROM contest_custom_problems
                   WHERE contest_id=? AND problem_id=?''',
                (contest_id, pid)
            ).fetchone()

        if row:
            p = {
                'id': row['problem_id'],
                'title': row['title'],
                'statement': row['statement'],
                'input_desc': row['input_desc'],
                'output_desc': row['output_desc'],
                'subtasks': json.loads(row['subtasks_json']),
                'total_score': row['total_score'],
                'time_limit': row['time_limit'],
                'memory_limit': row['memory_limit'],
                'use_freopen': bool(row['use_freopen']),
                'input_file': row['input_file'],
                'output_file': row['output_file']
            }
        else:
            p = next((x for x in problems() if str(x['id']) == pid), None)

        if not p:
            return jsonify(error='Không tìm thấy bài.'), 404

        try:
            job_id, submission_id = enqueue(
                app, user['id'], p, code, language, contest_id=contest_id
            )
        except QueueFullError as exc:
            return jsonify(error=str(exc)), 429

        return jsonify(
            submission_id=submission_id,
            job_id=job_id,
            status='Queued',
            message='Đã nhận bài thi. Đang chấm...'
        ), 202
    
    @app.put('/api/admin/contests/<int:contest_id>/problem-score/<pid>')
    def admin_update_library_problem_score(contest_id, pid):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403
        data = request.get_json(silent=True) or {}
        try:
            new_score = float(data.get('total_score'))
            if not math.isfinite(new_score) or new_score <= 0 or new_score > 100000:
                raise ValueError()
        except (TypeError, ValueError, OverflowError):
            return jsonify(error='Điểm tối đa phải là số dương hợp lệ.'), 400

        with connect(app.config['DATABASE_PATH']) as db:
            row = db.execute(
                '''SELECT total_score FROM contest_problems
                   WHERE contest_id=? AND problem_id=?''',
                (contest_id, pid)
            ).fetchone()
            if not row:
                return jsonify(error='Bài không thuộc đề thi này.'), 404
            custom = db.execute(
                '''SELECT subtasks_json, total_score FROM contest_custom_problems
                   WHERE contest_id=? AND problem_id=?''',
                (contest_id, pid)
            ).fetchone()
            old_score = float(row['total_score'] or 0)
            if custom:
                subtasks = json.loads(custom['subtasks_json'] or '[]')
                if old_score <= 0 or not subtasks:
                    return jsonify(error='Không thể điều chỉnh thang điểm bài này.'), 400
                ratio = new_score / old_score
                for subtask in subtasks:
                    subtask['score'] = float(subtask.get('score', 0)) * ratio
                if subtasks:
                    # Bảo đảm tổng điểm subtask khớp tuyệt đối với điểm tối đa mới.
                    subtasks[-1]['score'] = (
                        new_score - math.fsum(
                            float(s['score']) for s in subtasks[:-1]
                        )
                    )
                db.execute(
                    '''UPDATE contest_custom_problems
                       SET total_score=?, subtasks_json=?
                       WHERE contest_id=? AND problem_id=?''',
                    (new_score, json.dumps(subtasks, ensure_ascii=False), contest_id, pid)
                )
            db.execute(
                '''UPDATE contest_problems SET total_score=?
                   WHERE contest_id=? AND problem_id=?''',
                (new_score, contest_id, pid)
            )
        return jsonify(ok=True, total_score=new_score)

    # SỬA NỘI DUNG BÀI RIÊNG TRONG CONTEST
    @app.put('/api/admin/contests/<int:contest_id>/problems/<pid>')
    def admin_update_contest_problem(contest_id, pid):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        d = request.get_json(silent=True) or {}

        with connect(app.config['DATABASE_PATH']) as db:
            old = db.execute(
                '''SELECT * FROM contest_custom_problems
                   WHERE contest_id=? AND problem_id=?''',
                (contest_id, pid)
            ).fetchone()

        if not old:
            return jsonify(
                error='Không tìm thấy bài riêng trong contest.'
            ), 404

        title = str(d.get('title', old['title'] or '')).strip()
        statement = str(
            d.get('statement', old['statement'] or '')
        ).strip()
        input_desc = str(
            d.get('input_desc', old['input_desc'] or '')
        ).strip()
        output_desc = str(
            d.get('output_desc', old['output_desc'] or '')
        ).strip()

        if not title or not statement:
            return jsonify(
                error='Tên bài và đề bài không được để trống.'
            ), 400

        try:
            subtasks = d.get('subtasks')
            if subtasks is None:
                subtasks = json.loads(old['subtasks_json'] or '[]')

            total_score = float(
                d.get('total_score', old['total_score'])
            )
            time_limit = float(
                d.get('time_limit', old['time_limit'])
            )
            memory_limit = int(
                d.get('memory_limit', old['memory_limit'])
            )

            if (
                not math.isfinite(total_score)
                or not math.isfinite(time_limit)
                or total_score <= 0
                or time_limit <= 0
                or memory_limit <= 0
            ):
                raise ValueError()

            if not isinstance(subtasks, list) or not subtasks:
                return jsonify(
                    error='Bài phải có ít nhất một subtask.'
                ), 400

            score_sum = 0
            subtask_ids = set()

            for s in subtasks:
                if not isinstance(s, dict):
                    raise ValueError()

                sid = str(s.get('id', '')).strip()
                name = str(s.get('name', '')).strip()
                score = float(s.get('score', 0))
                tests = s.get('tests')

                if (
                    not sid or not name
                    or not math.isfinite(score) or score <= 0
                    or sid in subtask_ids
                    or not isinstance(tests, list)
                    or not tests
                ):
                    raise ValueError()

                subtask_ids.add(sid)
                score_sum += score

                for t in tests:
                    if (not isinstance(t, dict)
                            or not isinstance(t.get('input'), str)
                            or not isinstance(t.get('output'), str)):
                        raise ValueError()

            if abs(score_sum - total_score) > 1e-9:
                return jsonify(
                    error='Tổng điểm subtask phải bằng điểm tối đa.'
                ), 400

        except (ValueError, TypeError, OverflowError):
            return jsonify(
                error='Dữ liệu subtask hoặc giới hạn không hợp lệ.'
            ), 400

        with connect(app.config['DATABASE_PATH']) as db:
            db.execute(
                '''UPDATE contest_custom_problems
                   SET title=?, statement=?, input_desc=?, output_desc=?,
                       subtasks_json=?, total_score=?, time_limit=?,
                       memory_limit=?, sample_input=?, sample_output=?
                   WHERE contest_id=? AND problem_id=?''',
                (
                    title,
                    statement,
                    input_desc,
                    output_desc,
                    json.dumps(subtasks, ensure_ascii=False),
                    total_score,
                    time_limit,
                    memory_limit,
                    str(d.get(
                        'sample_input', old['sample_input'] or ''
                    )),
                    str(d.get(
                        'sample_output', old['sample_output'] or ''
                    )),
                    contest_id,
                    pid
                )
            )

        return jsonify(
            ok=True,
            message='Đã cập nhật bài riêng trong contest.'
        )

    # ==================== ADMIN CONTEST API ====================

    @app.get('/api/admin/contests/<int:contest_id>/full')
    def admin_get_full_contest(contest_id):
        """Chi tiết đầy đủ của một đề, chỉ admin được xem (bao gồm test chấm)."""
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        with connect(app.config['DATABASE_PATH']) as db:
            contest = get_contest_data(
                contest_id, allow_hidden=True, db=db
            )
            if not contest:
                return jsonify(error='Không tìm thấy đề thi.'), 404

            custom_rows = db.execute(
                '''SELECT problem_id, subtasks_json
                   FROM contest_custom_problems WHERE contest_id=?''',
                (contest_id,)
            ).fetchall()

        custom_subtasks = {
            str(row['problem_id']): json.loads(row['subtasks_json'] or '[]')
            for row in custom_rows
        }
        bank = {str(p['id']): p for p in problems()}

        for problem in contest.get('problems', []):
            pid = str(problem.get('id'))
            if problem.get('is_custom'):
                source_subtasks = custom_subtasks.get(pid, [])
            else:
                source_subtasks = bank.get(pid, {}).get('subtasks', [])

            # Gắn test đầy đủ vào đúng subtask; không đưa dữ liệu này ra API công khai.
            tests_by_id = {
                str(st.get('id')): st.get('tests', [])
                for st in source_subtasks
            }
            for subtask in problem.get('subtasks', []):
                subtask['tests'] = tests_by_id.get(str(subtask.get('id')), [])

        return jsonify(contest)

    @app.post('/api/admin/library/backup')
    def admin_backup_library_to_github():
        """Create a verified GitHub backup of the complete exam library."""
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        try:
            with connect(app.config['DATABASE_PATH']) as db:
                contest_rows = db.execute(
                    'SELECT id FROM contests ORDER BY id'
                ).fetchall()
                bank = {str(p['id']): p for p in problems()}
                contests = []
                referenced_media = set()

                for contest_row in contest_rows:
                    contest_id = int(contest_row['id'])
                    contest = get_contest_data(
                        contest_id, allow_hidden=True, db=db
                    )
                    if not contest:
                        continue

                    custom_rows = db.execute(
                        '''SELECT problem_id, subtasks_json
                           FROM contest_custom_problems
                           WHERE contest_id=?''',
                        (contest_id,)
                    ).fetchall()
                    custom_subtasks = {
                        str(row['problem_id']): json.loads(
                            row['subtasks_json'] or '[]'
                        )
                        for row in custom_rows
                    }

                    for problem in contest.get('problems', []):
                        pid = str(problem.get('id'))
                        if problem.get('is_custom'):
                            source_subtasks = custom_subtasks.get(pid, [])
                        else:
                            source_subtasks = bank.get(pid, {}).get('subtasks', [])
                        tests_by_id = {
                            str(st.get('id')): st.get('tests', [])
                            for st in source_subtasks
                        }
                        for subtask in problem.get('subtasks', []):
                            subtask['tests'] = tests_by_id.get(
                                str(subtask.get('id')), []
                            )
                        for attachment in problem.get('attachments', []):
                            if isinstance(attachment, dict) and attachment.get('id'):
                                referenced_media.add(str(attachment['id']))

                    contests.append(contest)

                media = []
                if referenced_media:
                    media_ids = sorted(referenced_media)
                    placeholders = ','.join('?' for _ in media_ids)
                    media_rows = db.execute(
                        f'''SELECT id, filename, mime_type, content
                            FROM contest_media
                            WHERE id IN ({placeholders})
                            ORDER BY id''',
                        media_ids
                    ).fetchall()
                    for asset in media_rows:
                        media.append({
                            'id': asset['id'],
                            'filename': asset['filename'],
                            'mime_type': asset['mime_type'],
                            'content_base64': base64.b64encode(
                                bytes(asset['content'])
                            ).decode('ascii')
                        })

            backup = {
                'format': 'trantu-oj-library-backup',
                'version': 1,
                'created_at': datetime.now().astimezone().isoformat(),
                'contest_count': len(contests),
                'media_count': len(media),
                'contests': contests,
                'media': media
            }
            content = json.dumps(
                backup,
                ensure_ascii=False,
                indent=2,
                default=lambda value: (
                    value.isoformat()
                    if hasattr(value, 'isoformat')
                    else str(value)
                )
            )
            raw = content.encode('utf-8')
            if len(raw) > 60 * 1024 * 1024:
                return jsonify(
                    error='Bản sao lưu vượt 60 MB. Hãy giảm dung lượng tệp ảnh/PDF trước.'
                ), 413

            branch = (os.getenv('GITHUB_BRANCH') or 'main').strip()
            path = '/contents/backups/library-backup.json'
            sha = None
            try:
                current = github_request(
                    path + '?ref=' + quote(branch, safe='')
                )
                sha = current.get('sha')
            except RuntimeError as exc:
                if '404' not in str(exc):
                    raise

            payload = {
                'message': 'Backup exam library from TranTu Online Judge',
                'content': base64.b64encode(raw).decode('ascii'),
                'branch': branch
            }
            if sha:
                payload['sha'] = sha

            github_request(path, method='PUT', payload=payload)

            saved = github_request(
                path + '?ref=' + quote(branch, safe='')
            )
            saved_content = saved.get('content', '')
            if not saved_content and saved.get('sha'):
                blob = github_request('/git/blobs/' + saved['sha'])
                saved_content = blob.get('content', '')
            verified = json.loads(
                base64.b64decode(saved_content).decode('utf-8')
            )
            if (
                verified.get('format') != 'trantu-oj-library-backup'
                or len(verified.get('contests', [])) != len(contests)
            ):
                raise RuntimeError(
                    'GitHub đã nhận tệp nhưng kiểm tra dữ liệu không khớp.'
                )

            return jsonify(
                ok=True,
                message='Đã sao lưu và xác minh thư viện trên GitHub.',
                contest_count=len(contests),
                media_count=len(media),
                path='backups/library-backup.json',
                commit_url=saved.get('html_url')
            )
        except Exception as exc:
            app.logger.exception('Lỗi sao lưu thư viện lên GitHub')
            return jsonify(error='Sao lưu thất bại: ' + str(exc)), 500

    @app.get('/api/admin/contests')
    def admin_list_contests():
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403
        with connect(app.config['DATABASE_PATH']) as db:
            rows = db.execute(
                'SELECT * FROM contests ORDER BY id DESC'
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item['is_visible'] = bool(item['is_visible'])
            item['state'] = contest_state(item)
            result.append(item)
        return jsonify(result)

    
    
    @app.post('/api/admin/contest-media')
    def admin_upload_contest_media():
        if not admin_required(): return jsonify(error='Chỉ admin.'), 403
        files = request.files.getlist('files')
        if not files or len(files) > 10: return jsonify(error='Chọn từ 1 đến 10 ảnh/PDF.'), 400
        allowed = {'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.gif':'image/gif','.pdf':'application/pdf'}
        saved, total = [], 0
        try:
            with connect(app.config['DATABASE_PATH']) as db:
                for file in files:
                    filename = Path(file.filename or '').name
                    ext = Path(filename).suffix.lower()
                    mime = allowed.get(ext)
                    if not mime: return jsonify(error='Chỉ hỗ trợ PNG, JPG, WEBP, GIF và PDF.'), 400
                    content = file.read(12 * 1024 * 1024 + 1)
                    total += len(content)
                    if not content or len(content) > 12 * 1024 * 1024 or total > 24 * 1024 * 1024: return jsonify(error='Mỗi tệp tối đa 12 MB, tổng tối đa 24 MB.'), 400
                    if ext == '.pdf' and not content.startswith(b'%PDF-'): return jsonify(error='PDF không hợp lệ.'), 400
                    if ext == '.png' and not content.startswith(bytes([137,80,78,71,13,10,26,10])): return jsonify(error='PNG không hợp lệ.'), 400
                    if ext in ('.jpg','.jpeg') and not content.startswith(bytes([255,216,255])): return jsonify(error='JPEG không hợp lệ.'), 400
                    aid = uuid.uuid4().hex
                    db.execute('INSERT INTO contest_media (id, filename, mime_type, content) VALUES (?, ?, ?, ?)', (aid, filename[:240], mime, content))
                    saved.append({'id':aid,'filename':filename[:240],'mime_type':mime,'url':'/api/contest-media/'+aid})
            return jsonify(ok=True, files=saved), 201
        except Exception as exc:
            app.logger.exception('Lỗi tải tệp đính kèm')
            return jsonify(error='Không tải được tệp: '+str(exc)), 500

    @app.get('/api/contest-media/<asset_id>')
    def get_contest_media(asset_id):
        with connect(app.config['DATABASE_PATH']) as db:
            asset = db.execute('SELECT filename, mime_type, content FROM contest_media WHERE id=?', (asset_id,)).fetchone()
        if not asset: return jsonify(error='Không tìm thấy tệp.'), 404
        response = app.response_class(bytes(asset['content']), mimetype=asset['mime_type'])
        response.headers['Content-Disposition'] = 'inline'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        return response
    @app.post('/api/admin/contests')
    def admin_create_contest():
        admin = admin_required()
        if not admin:
            return jsonify(error='Chỉ admin.'), 403

        d = request.get_json(silent=True) or {}

        title = str(d.get('title', '')).strip()
        description = str(d.get('description', '')).strip()
        problem_ids = d.get('problem_ids', [])
        custom_problems = d.get('custom_problems', [])
        visible = d.get('is_visible', True)

        if not title or len(title) > 160:
            return jsonify(error='Tên cuộc thi không hợp lệ.'), 400

        if len(description) > 5000:
            return jsonify(error='Mô tả tối đa 5000 ký tự.'), 400

        if not isinstance(visible, bool):
            return jsonify(error='Trạng thái hiển thị không hợp lệ.'), 400

        if not isinstance(problem_ids, list):
            return jsonify(error='problem_ids phải là danh sách.'), 400

        if not isinstance(custom_problems, list):
            return jsonify(error='custom_problems phải là danh sách.'), 400

        if not problem_ids and not custom_problems:
            return jsonify(
                error='Chọn ít nhất một bài ngân hàng hoặc thêm bài riêng.'
            ), 400

        try:
            # Chỉ lưu ngày thi do admin chọn; end_time được giữ ở mốc xa
            # để tương thích cấu trúc DB cũ, không hiển thị/nhập thời gian kết thúc.
            exam_date = str(d.get('exam_date', '')).strip()
            if not exam_date:
                # Tương thích các client cũ gửi start_time.
                exam_date = str(d.get('start_time', '2000-01-01')).strip()[:10]
            start = datetime.strptime(exam_date, '%Y-%m-%d')
            end = datetime(9999, 12, 31, 23, 59)

            bank_problems = {
                str(p['id']): p for p in problems()
            }

            # Kiểm tra các bài lấy từ ngân hàng đề.
            ids = []

            for value in problem_ids:
                pid = str(value).strip()

                if not pid or pid not in bank_problems:
                    return jsonify(
                        error='Không tìm thấy bài: ' + pid
                    ), 400

                if pid not in ids:
                    ids.append(pid)

            # Kiểm tra các bài riêng của Contest.
            custom_ids = set()
            checked_custom = []

            for p in custom_problems:
                if not isinstance(p, dict):
                    return jsonify(
                        error='Mỗi bài riêng phải là một object.'
                    ), 400

                pid = str(p.get('id', '')).strip()
                problem_title = str(p.get('title', '')).strip()
                statement = str(p.get('statement', '')).strip()

                attachments = p.get('attachments', [])
                has_attachments = isinstance(attachments, list) and len(attachments) > 0

                if not pid or not problem_title or (not statement and not has_attachments):
                    return jsonify(
                        error='Bài riêng phải có ID, tên và nội dung đề bài hoặc ít nhất một ảnh/PDF đính kèm.'
                    ), 400

                if pid in bank_problems:
                    return jsonify(
                        error=f'ID {pid} đã tồn tại trong ngân hàng đề.'
                    ), 400

                if pid in ids or pid in custom_ids:
                    return jsonify(
                        error=f'ID bài bị trùng: {pid}'
                    ), 400

                subtasks = p.get('subtasks')

                if not isinstance(subtasks, list) or not subtasks:
                    return jsonify(
                        error=f'Bài {pid} phải có ít nhất một subtask.'
                    ), 400

                try:
                    total_score = float(p.get('total_score', 0))
                    time_limit = float(p.get('time_limit', 1))
                    memory_limit = int(p.get('memory_limit', 256000))
                except (ValueError, TypeError, OverflowError):
                    return jsonify(
                        error=f'Thông số bài {pid} không hợp lệ.'
                    ), 400

                if not all(
                    __import__('math').isfinite(x)
                    for x in (total_score, time_limit)
                ):
                    return jsonify(
                        error=f'Thông số bài {pid} không hợp lệ.'
                    ), 400

                if (
                    total_score <= 0
                    or time_limit <= 0
                    or memory_limit <= 0
                ):
                    return jsonify(
                        error=f'Điểm, thời gian và bộ nhớ của {pid} phải dương.'
                    ), 400

                score_sum = 0
                subtask_ids = set()

                for s in subtasks:
                    if not isinstance(s, dict):
                        return jsonify(
                            error=f'Subtask của {pid} không hợp lệ.'
                        ), 400

                    sid = str(s.get('id', '')).strip()
                    name = str(s.get('name', '')).strip()
                    tests = s.get('tests')

                    try:
                        score = float(s.get('score', 0))
                    except (ValueError, TypeError, OverflowError):
                        return jsonify(
                            error=f'Điểm subtask của {pid} không hợp lệ.'
                        ), 400

                    if not __import__('math').isfinite(score):
                        return jsonify(
                            error=f'Điểm subtask của {pid} không hợp lệ.'
                        ), 400

                    if not sid or not name or score <= 0:
                        return jsonify(
                            error=f'Subtask của {pid} thiếu ID, tên hoặc điểm hợp lệ.'
                        ), 400

                    if sid in subtask_ids:
                        return jsonify(
                            error=f'ID subtask bị trùng trong bài {pid}: {sid}'
                        ), 400

                    if not isinstance(tests, list):
                        return jsonify(error=f'Danh sách test của subtask {sid} trong {pid} không hợp lệ.'), 400

                    for t in tests:
                        if (
                            not isinstance(t, dict)
                            or not isinstance(t.get('input'), str)
                            or not isinstance(t.get('output'), str)
                        ):
                            return jsonify(
                                error=f'Test của bài {pid} phải có input và output dạng chuỗi.'
                            ), 400

                    subtask_ids.add(sid)
                    score_sum += score

                if abs(score_sum - total_score) > 1e-9:
                    return jsonify(
                        error=f'Tổng điểm subtasks của {pid} phải bằng total_score.'
                    ), 400

                set_freopen_settings(p)
                custom_ids.add(pid)
                checked_custom.append({
                    **p,
                    'id': pid,
                    'title': problem_title,
                    'statement': statement,
                    'total_score': total_score,
                    'time_limit': time_limit,
                    'memory_limit': memory_limit
                })

        except (ValueError, TypeError) as exc:
            return jsonify(error=str(exc)), 400
        except Exception as exc:
            app.logger.exception('Lỗi kiểm tra dữ liệu Contest')
            return jsonify(error='Dữ liệu Contest không hợp lệ: ' + str(exc)), 400

        try:
            with connect(app.config['DATABASE_PATH']) as db:
                cur = db.execute(
                    '''INSERT INTO contests
                       (title, description, start_time, end_time,
                        is_visible, created_by)
                       VALUES (?, ?, ?, ?, ?, ?)''',
                    (
                        title,
                        description,
                        start.isoformat(timespec='minutes'),
                        end.isoformat(timespec='minutes'),
                        int(visible),
                        admin['id']
                    )
                )

                contest_id = cur.lastrowid

                # Lưu các bài lấy từ ngân hàng đề.
                for i, pid in enumerate(ids):
                    db.execute(
                        '''INSERT INTO contest_problems
                           (contest_id, problem_id, position, total_score)
                           VALUES (?, ?, ?, ?)''',
                        (
                            contest_id,
                            pid,
                            i,
                            float(bank_problems[pid]['total_score'])
                        )
                    )

                for p in checked_custom:
                    attachments = p.get('attachments', [])
                    if not isinstance(attachments, list) or len(attachments) > 10:
                        return jsonify(error='Danh sách tệp đính kèm không hợp lệ.'), 400
                    verified = []
                    for item in attachments:
                        aid = str(item.get('id', '')) if isinstance(item, dict) else ''
                        asset = db.execute('SELECT id, filename, mime_type FROM contest_media WHERE id=?', (aid,)).fetchone()
                        if not asset:
                            return jsonify(error='Không tìm thấy tệp đính kèm.'), 400
                        verified.append({'id': asset['id'], 'filename': asset['filename'], 'mime_type': asset['mime_type'], 'url': '/api/contest-media/' + asset['id'], 'page': max(1, int(item.get('page') or 1)) if isinstance(item, dict) else 1, 'crop': item.get('crop') if isinstance(item, dict) and isinstance(item.get('crop'), dict) else None})
                    p['attachments'] = verified

                # Lưu đề riêng và danh sách bài thi của Contest.
                for i, p in enumerate(checked_custom, start=len(ids)):
                    pid = p['id']

                    db.execute(
                        '''INSERT INTO contest_custom_problems
                           (contest_id, problem_id, title, statement,
                            input_desc, output_desc, subtasks_json,
                            total_score, time_limit, memory_limit,
                            sample_input, sample_output, attachments_json,
                            use_freopen, input_file, output_file)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                        (
                            contest_id,
                            pid,
                            p['title'],
                            p['statement'],
                            str(p.get('input_desc', '')),
                            str(p.get('output_desc', '')),
                            json.dumps(p['subtasks'], ensure_ascii=False),
                            p['total_score'],
                            p['time_limit'],
                            p['memory_limit'],
                            str(p.get('sample_input', '')),
                            str(p.get('sample_output', '')),
                            json.dumps(p.get('attachments', []), ensure_ascii=False),
                            int(bool(p.get('use_freopen', False))),
                            str(p.get('input_file', '')) if p.get('use_freopen') else '',
                            str(p.get('output_file', '')) if p.get('use_freopen') else ''
                        )
                    )

                    db.execute(
                        '''INSERT INTO contest_problems
                           (contest_id, problem_id, position, total_score)
                           VALUES (?, ?, ?, ?)''',
                        (
                            contest_id,
                            pid,
                            i,
                            p['total_score']
                        )
                    )

        except DB_INTEGRITY_ERRORS as exc:
            return jsonify(
                error='Không lưu được Contest do dữ liệu trùng hoặc không hợp lệ: '
                      + str(exc)
            ), 400
        except Exception as exc:
            app.logger.exception('Không tạo được Contest')
            return jsonify(
                error='Lỗi khi lưu Contest: ' + str(exc)
            ), 500

        return jsonify(ok=True, id=contest_id), 201



    # THEM BAI RIENG VAO CONTEST DA TAO
    @app.post('/api/admin/contests/<int:contest_id>/problems')
    def admin_append_contest_problems(contest_id):
        if not admin_required():
            return jsonify(error='Chi admin.'), 403
        data = request.get_json(silent=True) or {}
        custom_problems = data.get('custom_problems', [])
        if not isinstance(custom_problems, list) or not custom_problems:
            return jsonify(error='Hay gui mang JSON co it nhat mot bai.'), 400
        bank_ids = {str(p.get('id')) for p in problems(refresh=True)}
        checked, seen = [], set()
        for p in custom_problems:
            if not isinstance(p, dict):
                return jsonify(error='Moi bai phai la object JSON.'), 400
            pid = str(p.get('id', '')).strip()
            title = str(p.get('title', '')).strip()
            statement = str(p.get('statement', '')).strip()
            attachments = p.get('attachments', [])
            has_attachments = isinstance(attachments, list) and len(attachments) > 0
            if not pid or not title or (not statement and not has_attachments):
                return jsonify(error='Moi bai phai co ID, ten va noi dung de bai hoac it nhat mot anh/PDF dinh kem.'), 400
            if pid in bank_ids:
                return jsonify(error=f'ID {pid} da ton tai trong ngan hang de.'), 400
            if pid in seen:
                return jsonify(error=f'ID bai bi trung trong JSON: {pid}.'), 400
            if not isinstance(attachments, list) or len(attachments) > 10:
                return jsonify(error=f'Danh sach tep dinh kem cua {pid} khong hop le (toi da 10 tep).'), 400
            subtasks = p.get('subtasks')
            if not isinstance(subtasks, list) or not subtasks:
                return jsonify(error=f'Bai {pid} phai co it nhat mot subtask.'), 400
            try:
                total_score = float(p.get('total_score', 0))
                time_limit = float(p.get('time_limit', 1))
                memory_limit = int(p.get('memory_limit', 256000))
            except (TypeError, ValueError, OverflowError):
                return jsonify(error=f'Thong so bai {pid} khong hop le.'), 400
            if not math.isfinite(total_score) or not math.isfinite(time_limit) or total_score <= 0 or time_limit <= 0 or memory_limit <= 0:
                return jsonify(error=f'Thong so bai {pid} phai la so duong hop le.'), 400
            subtask_ids, score_sum = set(), 0.0
            for sub in subtasks:
                if not isinstance(sub, dict):
                    return jsonify(error=f'Subtask cua {pid} khong hop le.'), 400
                sid = str(sub.get('id', '')).strip()
                name = str(sub.get('name', '')).strip()
                tests = sub.get('tests')
                try:
                    score = float(sub.get('score', 0))
                except (TypeError, ValueError, OverflowError):
                    return jsonify(error=f'Diem subtask cua {pid} khong hop le.'), 400
                if not sid or not name or sid in subtask_ids or not math.isfinite(score) or score <= 0:
                    return jsonify(error=f'Subtask cua {pid} thieu thong tin hoac trung ID.'), 400
                if not isinstance(tests, list) or not tests:
                    return jsonify(error=f'Subtask {sid} cua {pid} phai co it nhat mot test.'), 400
                for test in tests:
                    if not isinstance(test, dict) or not isinstance(test.get('input'), str) or not isinstance(test.get('output'), str):
                        return jsonify(error=f'Test cua {pid} phai co input/output dang chuoi.'), 400
                subtask_ids.add(sid)
                score_sum += score
            if abs(score_sum - total_score) > 1e-9:
                return jsonify(error=f'Tong diem subtask cua {pid} phai bang total_score.'), 400
            try:
                set_freopen_settings(p)
            except ValueError as exc:
                return jsonify(error=f'Cau hinh freopen cua {pid} khong hop le: {exc}.'), 400
            seen.add(pid)
            checked.append({**p, 'id': pid, 'title': title, 'statement': statement,
                            'total_score': total_score, 'time_limit': time_limit,
                            'memory_limit': memory_limit})
        try:
            with connect(app.config['DATABASE_PATH']) as db:
                if not db.execute('SELECT id FROM contests WHERE id=?', (contest_id,)).fetchone():
                    return jsonify(error='Khong tim thay de thi.'), 404
                existing = {str(row['problem_id']) for row in db.execute('SELECT problem_id FROM contest_problems WHERE contest_id=?', (contest_id,)).fetchall()}
                duplicates = existing.intersection(seen)
                if duplicates:
                    return jsonify(error='Bai da co trong de: ' + ', '.join(sorted(duplicates))), 409
                next_position = db.execute('SELECT COALESCE(MAX(position), -1) + 1 AS n FROM contest_problems WHERE contest_id=?', (contest_id,)).fetchone()['n']
                for offset, p in enumerate(checked):
                    verified = []
                    for item in p.get('attachments', []):
                        aid = str(item.get('id', '')) if isinstance(item, dict) else ''
                        asset = db.execute('SELECT id, filename, mime_type FROM contest_media WHERE id=?', (aid,)).fetchone()
                        if not asset:
                            return jsonify(error='Khong tim thay tep dinh kem: ' + aid), 400
                        verified.append({
                            'id': asset['id'], 'filename': asset['filename'],
                            'mime_type': asset['mime_type'],
                            'url': '/api/contest-media/' + asset['id'],
                            'page': max(1, int(item.get('page') or 1)) if isinstance(item, dict) else 1,
                            'crop': item.get('crop') if isinstance(item, dict) and isinstance(item.get('crop'), dict) else None
                        })
                    db.execute('''INSERT INTO contest_custom_problems
                        (contest_id, problem_id, title, statement, input_desc, output_desc, subtasks_json, total_score, time_limit, memory_limit, sample_input, sample_output, attachments_json, use_freopen, input_file, output_file)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                        (contest_id, p['id'], p['title'], p['statement'],
                         str(p.get('input_desc', p.get('input', p.get('input_format', '')))),
                         str(p.get('output_desc', p.get('output', p.get('output_format', '')))),
                         json.dumps(p['subtasks'], ensure_ascii=False), p['total_score'],
                         p['time_limit'], p['memory_limit'], str(p.get('sample_input', '')),
                         str(p.get('sample_output', '')), json.dumps(verified, ensure_ascii=False),
                         int(bool(p.get('use_freopen', False))),
                         str(p.get('input_file', '')) if p.get('use_freopen') else '',
                         str(p.get('output_file', '')) if p.get('use_freopen') else ''))
                    db.execute('''INSERT INTO contest_problems (contest_id, problem_id, position, total_score) VALUES (?, ?, ?, ?)''',
                               (contest_id, p['id'], next_position + offset, p['total_score']))
        except DB_INTEGRITY_ERRORS as exc:
            return jsonify(error='Khong the them bai do ID trung/du lieu khong hop le: ' + str(exc)), 409
        except Exception as exc:
            app.logger.exception('Khong them duoc bai vao Contest')
            return jsonify(error='Loi khi them bai: ' + str(exc)), 500
        return jsonify(ok=True, added=len(checked), message=f'Da them {len(checked)} bai vao de.'), 201

    @app.put('/api/admin/contests/<int:contest_id>')
    def admin_update_contest(contest_id):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        d = request.get_json(silent=True) or {}
        title = str(d.get('title', '')).strip()
        description = str(d.get('description', '')).strip()
        visible = d.get('is_visible', True)

        if not title or len(title) > 160:
            return jsonify(error='Tên cuộc thi không hợp lệ.'), 400

        if len(description) > 5000:
            return jsonify(error='Mô tả tối đa 5000 ký tự.'), 400

        if not isinstance(visible, bool):
            return jsonify(error='Trạng thái hiển thị không hợp lệ.'), 400

        try:
            start = datetime(2000, 1, 1, 0, 0)
            end = datetime(9999, 12, 31, 23, 59)
        except (ValueError, TypeError) as exc:
            return jsonify(error=str(exc)), 400

        with connect(app.config['DATABASE_PATH']) as db:
            exists = db.execute(
                'SELECT id FROM contests WHERE id=?',
                (contest_id,)
            ).fetchone()

            if not exists:
                return jsonify(error='Không tìm thấy cuộc thi.'), 404

            db.execute(
                '''UPDATE contests
                   SET title=?, description=?, start_time=?,
                       end_time=?, is_visible=?
                   WHERE id=?''',
                (
                    title,
                    description,
                    start.isoformat(timespec='minutes'),
                    end.isoformat(timespec='minutes'),
                    int(visible),
                    contest_id
                )
            )

        return jsonify(
            ok=True,
            id=contest_id,
            message='Đã cập nhật thông tin Contest.'
        )



    @app.delete('/api/admin/contests/<int:contest_id>')
    def admin_delete_contest(contest_id):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403
        with connect(app.config['DATABASE_PATH']) as db:
            exists = db.execute(
                'SELECT id FROM contests WHERE id=?',
                (contest_id,)
            ).fetchone()
            if not exists:
                return jsonify(error='Không tìm thấy cuộc thi.'), 404
            # Cho phép xóa đề kể cả khi đã có bài nộp.
            # submissions.contest_id dùng ON DELETE SET NULL nên lịch sử
            # bài nộp và mã nguồn vẫn được giữ lại, chỉ bỏ liên kết tới đề.
            db.execute('DELETE FROM contests WHERE id=?', (contest_id,))
        return jsonify(ok=True)
            # ==================== SỬA TEST TRONG CONTEST ====================

    @app.put(
        '/api/admin/contests/<int:contest_id>/problems/<pid>/tests'
    )
    def admin_update_contest_tests(contest_id, pid):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        d = request.get_json(silent=True) or {}
        subtasks = d.get('subtasks')

        if not isinstance(subtasks, list) or not subtasks:
            return jsonify(
                error='Phải có ít nhất một subtask.'
            ), 400

        # Kiểm tra cấu trúc subtasks và test.
        ids = set()
        score_sum = 0

        try:
            for s in subtasks:
                if not isinstance(s, dict):
                    raise ValueError('Subtask không hợp lệ.')

                sid = str(s.get('id', '')).strip()
                name = str(s.get('name', '')).strip()
                score = float(s.get('score', 0))
                tests = s.get('tests')

                if not sid or not name or sid in ids:
                    raise ValueError(
                        'ID subtask thiếu hoặc bị trùng.'
                    )

                if score <= 0 or not math.isfinite(score):
                    raise ValueError('Điểm subtask không hợp lệ.')

                if not isinstance(tests, list) or not tests:
                    raise ValueError(
                        f'Subtask {sid} phải có ít nhất một test.'
                    )

                for t in tests:
                    if (
                        not isinstance(t, dict)
                        or not isinstance(t.get('input'), str)
                        or not isinstance(t.get('output'), str)
                    ):
                        raise ValueError(
                            f'Test trong subtask {sid} phải có input '
                            'và output dạng chuỗi.'
                        )

                ids.add(sid)
                score_sum += score

        except (ValueError, TypeError, OverflowError) as exc:
            return jsonify(error=str(exc)), 400

        with connect(app.config['DATABASE_PATH']) as db:
            member = db.execute(
                '''SELECT problem_id FROM contest_problems
                   WHERE contest_id=? AND problem_id=?''',
                (contest_id, pid)
            ).fetchone()

            custom = db.execute(
                '''SELECT * FROM contest_custom_problems
                   WHERE contest_id=? AND problem_id=?''',
                (contest_id, pid)
            ).fetchone()

        if not member:
            return jsonify(
                error='Bài này không thuộc contest.'
            ), 404

        # Trường hợp 1: bài riêng của contest.
        if custom:
            try:
                total_score = float(custom['total_score'])
            except (ValueError, TypeError, OverflowError):
                return jsonify(
                    error='Điểm tối đa của bài không hợp lệ.'
                ), 400

            if (
                not math.isfinite(total_score)
                or total_score <= 0
                or abs(score_sum - total_score) > 1e-9
            ):
                return jsonify(
                    error='Tổng điểm subtask phải bằng điểm tối đa.'
                ), 400

            with connect(app.config['DATABASE_PATH']) as db:
                db.execute(
                    '''UPDATE contest_custom_problems
                       SET subtasks_json=?
                       WHERE contest_id=? AND problem_id=?''',
                    (
                        json.dumps(subtasks, ensure_ascii=False),
                        contest_id,
                        pid
                    )
                )

            return jsonify(
                ok=True,
                type='custom',
                message='Đã cập nhật test của bài riêng trong contest.'
            )

        # Trường hợp 2: bài lấy từ ngân hàng đề.
        try:
            bank = problems(refresh=True)
            idx = next(
                (
                    i for i, p in enumerate(bank)
                    if str(p.get('id')) == pid
                ),
                None
            )

            if idx is None:
                return jsonify(
                    error='Không tìm thấy bài trong ngân hàng đề.'
                ), 404

            total_score = float(bank[idx]['total_score'])

            if (
                not math.isfinite(total_score)
                or total_score <= 0
                or abs(score_sum - total_score) > 1e-9
            ):
                return jsonify(
                    error='Tổng điểm subtask phải bằng điểm tối đa '
                          'của bài trong ngân hàng.'
                ), 400

            # Chỉ thay tests/subtasks, giữ nguyên các trường khác.
            bank[idx]['subtasks'] = subtasks

            save_problems(bank, app.config['PROBLEMS_PATH'])
            update_problems_cache(bank)

        except Exception as exc:
            app.logger.exception('Lỗi cập nhật test ngân hàng đề')
            return jsonify(
                error='Không lưu được test lên ngân hàng/GitHub: '
                      + str(exc)
            ), 500

        return jsonify(
            ok=True,
            type='bank',
            message='Đã cập nhật test và lưu ngân hàng đề lên GitHub.'
        )
        # Admin lấy đầy đủ subtasks và tests của bài trong Contest
    @app.get(
        '/api/admin/contests/<int:contest_id>/problems/<pid>/tests'
    )
    def admin_get_contest_tests(contest_id, pid):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        with connect(app.config['DATABASE_PATH']) as db:
            member = db.execute(
                '''SELECT problem_id FROM contest_problems
                   WHERE contest_id=? AND problem_id=?''',
                (contest_id, pid)
            ).fetchone()

            custom = db.execute(
                '''SELECT subtasks_json, total_score
                   FROM contest_custom_problems
                   WHERE contest_id=? AND problem_id=?''',
                (contest_id, pid)
            ).fetchone()

        if not member:
            return jsonify(error='Bài này không thuộc Contest.'), 404

        # Bài riêng của Contest
        if custom:
            subtasks = json.loads(custom['subtasks_json'] or '[]')
            total_score = custom['total_score']

        # Bài lấy từ ngân hàng đề
        else:
            bank = problems(refresh=True)
            problem = next(
                (p for p in bank if str(p.get('id')) == pid),
                None
            )

            if not problem:
                return jsonify(error='Không tìm thấy bài.'), 404

            subtasks = problem.get('subtasks', [])
            total_score = problem.get('total_score', 10)

        return jsonify(
            ok=True,
            subtasks=subtasks,
            total_score=total_score
        )

    # ==================== ADMIN PROBLEM API ===================

    # Lưu ngân hàng đề lên GitHub thủ công
    @app.post('/api/admin/problems/save')
    def admin_save_problem_bank():
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        if not all(os.getenv(key) for key in (
            'GITHUB_TOKEN',
            'GITHUB_OWNER',
            'GITHUB_REPO'
        )):
            return jsonify(
                error='Chưa cấu hình đủ GITHUB_TOKEN, GITHUB_OWNER, GITHUB_REPO.'
            ), 500

        try:
            data = problems()
            save_problems(data, app.config['PROBLEMS_PATH'])

            return jsonify(
                ok=True,
                count=len(data),
                message=f'Đã lưu thành công {len(data)} bài tập lên GitHub.'
            )
        except Exception as e:
            return jsonify(error=str(e)), 500
    @app.get('/api/admin/problems')
    def admin_list():
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403
        return jsonify(problems())

    @app.post('/api/admin/problems')
    def admin_create():
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403
        d = request.get_json(silent=True) or {}
        try:
            old = problems(refresh=True)
            if not d.get('id') or any(p['id'] == d['id'] for p in old):
                return jsonify(error='ID thiếu hoặc đã tồn tại.'), 400
            d['published'] = False
            set_freopen_settings(d)
            validate_problem(d)
            old.append(d)
            save_problems(old, app.config['PROBLEMS_PATH'])
            update_problems_cache(old)
            return jsonify(ok=True, id=d['id']), 201
        except Exception as e:
            return jsonify(error=str(e)), 400

    @app.put('/api/admin/problems/<pid>')
    def admin_update(pid):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        d = request.get_json(silent=True) or {}

        try:
            old = problems()
            idx = next(
                (i for i, p in enumerate(old) if str(p['id']) == pid),
                None
            )

            if idx is None:
                return jsonify(error='Không tìm thấy bài.'), 404

            d['id'] = pid
            d['published'] = bool(d.get('published', old[idx].get('published', True)))
            d['author'] = str(
                d.get('author', old[idx].get('author', ''))
            ).strip()

            set_freopen_settings(d, old[idx])
            validate_problem(d)

            old[idx] = d

            save_problems(old, app.config['PROBLEMS_PATH'])
            update_problems_cache(old)

            return jsonify(ok=True, id=pid)

        except Exception as e:
            return jsonify(error=str(e)), 400
    @app.post('/api/admin/problems/<pid>/publish')
    def admin_publish_problem(pid):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403
        try:
            old = problems(refresh=True)
            idx = next((i for i, p in enumerate(old) if str(p.get('id')) == str(pid)), None)
            if idx is None:
                return jsonify(error='Không tìm thấy bài.'), 404
            candidate = dict(old[idx])
            candidate['published'] = True
            validate_problem(candidate)
            old[idx] = candidate
            save_problems(old, app.config['PROBLEMS_PATH'])
            update_problems_cache(old)
            return jsonify(ok=True, id=pid, published=True)
        except Exception as e:
            return jsonify(error=str(e)), 400

    @app.delete('/api/admin/problems/<pid>')
    def admin_delete_problem(pid):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        try:
            old = problems(refresh=True)
            idx = next(
                (i for i, problem in enumerate(old)
                 if str(problem.get('id')) == str(pid)),
                None
            )

            if idx is None:
                return jsonify(error='Không tìm thấy bài.'), 404

            with connect(app.config['DATABASE_PATH']) as db:
                linked = db.execute(
                    'SELECT COUNT(*) AS n FROM contest_problems WHERE problem_id=?',
                    (pid,)
                ).fetchone()['n']

            if linked:
                return jsonify(
                    error='Bài đang được sử dụng trong Contest. Hãy gỡ bài khỏi Contest trước.'
                ), 409

            removed = old[idx]
            new = old[:idx] + old[idx + 1:]

            save_history(
                app.config['DATABASE_PATH'],
                'delete_problem',
                old,
                new,
                [removed]
            )
            save_problems(new, app.config['PROBLEMS_PATH'])
            update_problems_cache(new)

            return jsonify(
                ok=True,
                id=pid,
                message='Đã xóa bài tập và lưu lịch sử khôi phục.'
            )
        except Exception as e:
            app.logger.exception('Lỗi xóa bài tập')
            return jsonify(error=str(e)), 500

    # XÓA CÁC BÀI TRÙNG NỘI DUNG
    @app.post('/api/admin/problems/remove-duplicates')
    def admin_remove_duplicates():
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403

        try:
            old = problems()
            new, removed = remove_duplicates(old)

            if not removed:
                return jsonify(
                    ok=True,
                    removed=0,
                    remaining=len(new),
                    message='Không tìm thấy bài trùng.'
                )

            save_history(
                app.config['DATABASE_PATH'],
                'remove_duplicates',
                old,
                new,
                removed
            )

            save_problems(new, app.config['PROBLEMS_PATH'])
            update_problems_cache(new)

            return jsonify(
                ok=True,
                removed=len(removed),
                remaining=len(new),
                message='Đã xóa các bài trùng thành công.'
            )

        except Exception as e:
            app.logger.exception('Lỗi xóa bài trùng')
            return jsonify(error=str(e)), 500

    
    

    # ==================== PROBLEM HISTORY ====================

    @app.get('/api/admin/problem-history')
    def admin_problem_history():
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403
        try:
            limit = int(request.args.get('limit', 100))
            offset = int(request.args.get('offset', 0))
        except (TypeError, ValueError):
            return jsonify(error='limit/offset không hợp lệ.'), 400
        return jsonify(
            get_history(app.config['DATABASE_PATH'], limit, offset)
        )

    @app.get('/api/admin/problem-history/<int:history_id>')
    def admin_problem_history_detail(history_id):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403
        item = get_history_detail(
            app.config['DATABASE_PATH'], history_id
        )
        if item is None:
            return jsonify(
                error='Không tìm thấy bản ghi lịch sử.'
            ), 404
        return jsonify(item)

    @app.post('/api/admin/problem-history/<int:history_id>/restore')
    def admin_problem_history_restore(history_id):
        if not admin_required():
            return jsonify(error='Chỉ admin.'), 403
        target = restore_history_data(
            app.config['DATABASE_PATH'], history_id
        )
        if target is None:
            return jsonify(
                error='Không tìm thấy bản ghi lịch sử.'
            ), 404

        try:
            validate_path = Path(
                app.config['PROBLEMS_PATH']
            ).with_suffix('.restore-check.json')
            validate_path.parent.mkdir(parents=True, exist_ok=True)
            validate_path.write_text(
                json.dumps(target, ensure_ascii=False),
                encoding='utf-8'
            )
            try:
                load_problems(validate_path)
            finally:
                validate_path.unlink(missing_ok=True)
        except Exception as exc:
            return jsonify(
                error='Không thể khôi phục dữ liệu: ' + str(exc)
            ), 400

        before = problems()
        save_history(
            app.config['DATABASE_PATH'],
            'restore_history', before, target
        )
        
        

        try:
            save_problems(target, app.config['PROBLEMS_PATH'])
            update_problems_cache(target)
        except Exception as exc:
            app.logger.exception('Lỗi khôi phục ngân hàng đề')
            return jsonify(
                error='Không thể lưu dữ liệu khôi phục: ' + str(exc)
            ), 500

        return jsonify(
            ok=True,
            restored_count=len(target),
            message='Đã khôi phục ngân hàng đề về trạng thái trước thao tác.'
        )

    @app.get('/admin/problem-history')
    def admin_problem_history_page():
        if not admin_required():
            return render_template('not_found.html'), 403
        return render_template('problem_history.html')

    @app.get('/admin/bulk-rename')
    def admin_bulk_rename_page():
        if not admin_required():
            return render_template('not_found.html'), 403
        return render_template('bulk_rename.html')

    register_admin_routes(
        app, connect, current_user, app.config['DATABASE_PATH']
    )
    register_ai_routes(app, current_user, connect, app.config['DATABASE_PATH'])

    # Nạp và kiểm tra ngân hàng bài một lần khi worker khởi động.
    # Tránh để request đầu tiên (và các request đồng thời) phải đọc + validate
    # toàn bộ problems.json, vốn có thể mất nhiều giây khi ngân hàng test lớn.
    try:
        _problem_bank_warm_started = time.perf_counter()
        _warm_problem_bank = problems()
        app.logger.info(
            'Problem bank warmed at startup: %s problems in %.1f ms',
            len(_warm_problem_bank),
            (time.perf_counter() - _problem_bank_warm_started) * 1000
        )
    except Exception:
        app.logger.exception(
            'Không thể nạp trước ngân hàng bài khi khởi động; '
            'API sẽ thử nạp khi có request.'
        )

    # Khôi phục bài chờ có snapshot; không gửi lại job đã Processing khi restart.
    recover_pending(app)
    return app


app = create_app()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
