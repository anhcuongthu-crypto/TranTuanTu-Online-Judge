
import time
import base64
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed


class JudgeError(RuntimeError):
    pass


class Judge0:
    def __init__(self, base_url, api_key='', session=None):
        self.base_url = base_url.rstrip('/')
        self.api_key = api_key
        self.session = session or requests.Session()

    def _headers(self):
        headers = {'Content-Type': 'application/json'}

        if self.api_key:
            headers['X-Auth-Token'] = self.api_key

        return headers

    def _payload(self, source, language_id, stdin, expected,
                 time_limit, memory_limit):
        time_limit = max(0.1, float(time_limit))

        
        language_id = int(language_id)
        configured_memory = max(2048, int(memory_limit))

        # Judge0's 2048 KB API minimum is too small for a normal GNU G++
        # process in this sandbox. Use a 32 MB floor for C++ so the runtime
        # itself is not killed before user code can execute. Keep larger
        # problem-specific limits unchanged.
        effective_memory = (
            max(32768, configured_memory)
            if language_id == 54
            else configured_memory
        )

        payload = {
            'source_code': source,
            'language_id': language_id,
            'stdin': stdin,
            'cpu_time_limit': time_limit,
            # Keep wall time close to the configured CPU limit.
            # The old 2-second floor let very small limits run far too long.
            'wall_time_limit': min(
                30.0, max(time_limit + 0.5, time_limit * 2)
            ),
            'memory_limit': effective_memory
        }
        if expected is not None:
            expected_bytes = expected.encode('utf-8') if isinstance(expected, str) else bytes(expected)
            # Provider limit: expected_output must be <=100 KB and contain no NUL.
            # Oversized outputs are checked locally after execution.
            if len(expected_bytes) <= 100 * 1024 and b'\\x00' not in expected_bytes:
                payload['expected_output'] = expected

        # Do not inject AddressSanitizer into judged C++ submissions:
        # its runtime overhead can exceed small problem memory limits and
        # cause the sandbox to kill even trivial programs (NZEC / Killed).

        return payload


    def _get_error_text(self, response):
        try:
            # Include the final URL and redirect chain so production logs can
            # distinguish a Judge0 redirect from a stale endpoint configuration.
            redirect_chain = []
            for item in getattr(response, 'history', []) or []:
                location = item.headers.get('Location', '')
                redirect_chain.append(
                    f"{item.status_code} -> {location or item.url}"
                )
            final_url = getattr(response, 'url', 'unknown')
            diagnostic = (
                f"URL cuối: {final_url}; "
                f"redirect: {' | '.join(redirect_chain) or 'none'}; "
            )
            return diagnostic + response.text[:3000]
        except Exception:
            return 'Không đọc được nội dung lỗi từ Judge0.'

    def _decode_field(self, value):
        if value is None:
            return None

        if not isinstance(value, str):
            return value

        try:
            raw = base64.b64decode(value, validate=True)
            return raw.decode('utf-8', errors='replace')
        except (ValueError, UnicodeError):
            return value

    def _format_result(self, data):
        status_data = data.get('status') or {}
        status = status_data.get('description')

        if not status:
            status_names = {
                1: 'In Queue',
                2: 'Processing',
                3: 'Accepted',
                4: 'Wrong Answer',
                5: 'Time Limit Exceeded',
                6: 'Compilation Error',
                7: 'Runtime Error (SIGSEGV)',
                8: 'Runtime Error (SIGXFSZ)',
                9: 'Runtime Error (SIGFPE)',
                10: 'Runtime Error (SIGABRT)',
                11: 'Runtime Error (NZEC)',
                12: 'Runtime Error (Other)',
                13: 'Internal Error',
                14: 'Exec Format Error'
            }
            status = status_names.get(
                data.get('status_id'), 'Unknown'
            )

        compile_output = self._decode_field(data.get('compile_output'))
        # Judge0-compatible providers may reject compiler_options entirely.
        # Hide warning-only compiler output for successful/non-compile-error
        # runs; keep the full diagnostics when compilation actually fails.
        if status != 'Compilation Error':
            compile_output = None

        return {
            'status': status,
            'time': data.get('time'),
            'memory': data.get('memory'),
            'stdout': self._decode_field(data.get('stdout')),
            'stderr': self._decode_field(data.get('stderr')),
            'compile_output': compile_output,
            'message': self._decode_field(data.get('message'))
        }

    def _create_submission(self, source, language_id, stdin,
                           expected, time_limit, memory_limit):
        payload = self._payload(
            source, language_id, stdin, expected,
            time_limit, memory_limit
        )

        try:
            response = self.session.post(
                self.base_url + '/submissions',
                params={
                    'base64_encoded': 'false',
                    'wait': 'false'
                },
                json=payload,
                headers=self._headers(),
                timeout=(3, 10)
            )

            if not response.ok:
                raise JudgeError(
                    'Judge0 tạo submission thất bại: '
                    + str(response.status_code) + ' '
                    + self._get_error_text(response)
                )

            data = response.json()
            token = data.get('token')

            if not token:
                raise JudgeError(
                    'Judge0 không trả token: '
                    + str(data)[:1000]
                )

            return token

        except requests.RequestException as exc:
            raise JudgeError(
                'Không kết nối được Judge0 khi gửi bài: '
                + str(exc)
            ) from exc

    def _get_submission(self, token):
        try:
            response = self.session.get(
                self.base_url + '/submissions/' + token,
                params={'base64_encoded': 'true'},
                headers=self._headers(),
                timeout=(3, 5)
            )

            if not response.ok:
                raise JudgeError(
                    'Judge0 truy vấn submission thất bại: '
                    + str(response.status_code) + ' '
                    + self._get_error_text(response)
                )

            return self._format_result(response.json())

        except requests.RequestException as exc:
            raise JudgeError(
                'Không truy vấn được kết quả Judge0: '
                + str(exc)
            ) from exc

    def _wait_for_submission(self, token, deadline=None):
        delay = 0.5
        errors = 0
        last_status = 'Unknown'

        if deadline is None:
            deadline = time.monotonic() + 60

        while time.monotonic() < deadline:
            try:
                result = self._get_submission(token)
                errors = 0
                last_status = result['status']

                print(
                    'Judge0 status:', last_status,
                    flush=True
                )

                if last_status not in ('In Queue', 'Processing'):
                    return result

            except JudgeError as exc:
                errors += 1
                print('Judge0 poll error:', str(exc), flush=True)

                if errors >= 5:
                    return {
                        'status': 'Judge Unavailable',
                        'message': str(exc)
                    }

            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(delay, remaining))
            delay = min(delay * 1.5, 2.0)

        return {
            'status': 'Judge Timeout',
            'message': 'Judge0 không trả kết quả trong thời gian chờ cho phép.'
        }

    def run(self, source, language_id, stdin, expected=None,
            time_limit=1.0, memory_limit=256000,
            max_wait_seconds=60):
        token = self._create_submission(
            source, language_id, stdin, expected,
            time_limit, memory_limit
        )

        return self._wait_for_submission(
            token,
            deadline=time.monotonic() + max(1, float(max_wait_seconds))
        )

    def _create_submissions_batch(self, payloads):
        # Rate limit của nhà cung cấp tính cả các request poll. Khi bị 429,
        # chờ theo Retry-After (nếu có) rồi thử lại với backoff.
        response = None
        for attempt in range(4):
            try:
                response = self.session.post(
                    self.base_url + '/submissions/batch',
                    params={'base64_encoded': 'false'},
                    json={'submissions': payloads},
                    headers=self._headers(),
                    timeout=(3, 15)
                )
            except requests.RequestException as exc:
                raise JudgeError(
                    'Không kết nối được Judge0 khi gửi batch: ' + str(exc)
                ) from exc

            if response.status_code != 429 or attempt == 3:
                break

            retry_after = response.headers.get('Retry-After', '')
            try:
                wait_seconds = float(retry_after)
            except (TypeError, ValueError):
                wait_seconds = 15 * (attempt + 1)

            wait_seconds = max(5, min(wait_seconds, 60))
            print(
                f'Judge0 rate limit 429; chờ {wait_seconds:.0f}s '
                f'rồi thử lại ({attempt + 1}/3).',
                flush=True
            )
            time.sleep(wait_seconds)

        if response is None:
            raise JudgeError('Judge0 không trả phản hồi khi gửi batch.')

        if response.status_code in (404, 405):
            return None

        if not response.ok:
            raise JudgeError(
                'Judge0 tạo batch thất bại: '
                + str(response.status_code) + ' '
                + self._get_error_text(response)
            )

        data = response.json()
        if isinstance(data, dict):
            data = data.get('submissions')

        if not isinstance(data, list) or len(data) != len(payloads):
            raise JudgeError('Judge0 trả về batch token không hợp lệ.')

        tokens = []
        for item in data:
            token = item.get('token') if isinstance(item, dict) else None
            if not token:
                raise JudgeError(
                    'Judge0 không tạo được một test trong batch: '
                    + str(item)[:500]
                )
            tokens.append(token)

        return tokens

    def _get_submissions_batch(self, tokens):
        try:
            response = self.session.get(
                self.base_url + '/submissions/batch',
                params={
                    'tokens': ','.join(tokens),
                    'base64_encoded': 'true'
                },
                headers=self._headers(),
                timeout=(3, 8)
            )
        except requests.RequestException as exc:
            raise JudgeError(
                'Không truy vấn được batch Judge0: ' + str(exc)
            ) from exc

        if response.status_code in (404, 405):
            return None

        if not response.ok:
            raise JudgeError(
                'Judge0 truy vấn batch thất bại: '
                + str(response.status_code) + ' '
                + self._get_error_text(response)
            )

        data = response.json()
        if isinstance(data, dict):
            data = data.get('submissions')

        if not isinstance(data, list):
            raise JudgeError('Judge0 trả về dữ liệu batch không hợp lệ.')

        return data

    def run_batch(self, source, language_id, tests,
                  time_limit=1.0, memory_limit=256000,
                  max_wait_seconds=90, progress_callback=None):
        if not tests:
            return []

        # Provider plan giới hạn tối đa 60 submissions đang chờ trên toàn tài khoản.
        # Chỉ tạo và chờ tối đa 20 test mỗi lượt; không tạo trước cả bộ 100 test,
        # tránh HTTP 429 "Too many pending submissions".
        if len(tests) > 20:
            combined = [None] * len(tests)
            for offset in range(0, len(tests), 20):
                chunk_tests = tests[offset:offset + 20]

                def report_chunk(chunk_results, start=offset):
                    if not isinstance(chunk_results, list):
                        return
                    for local_index, item in enumerate(chunk_results):
                        global_index = start + local_index
                        if global_index < len(combined):
                            combined[global_index] = item
                    if progress_callback:
                        progress_callback(list(combined))

                chunk_results = self.run_batch(
                    source,
                    language_id,
                    chunk_tests,
                    time_limit=time_limit,
                    memory_limit=memory_limit,
                    max_wait_seconds=max_wait_seconds,
                    progress_callback=report_chunk if progress_callback else None
                )
                combined[offset:offset + len(chunk_results)] = chunk_results
                if progress_callback:
                    try:
                        progress_callback(list(combined))
                    except Exception as exc:
                        print('Judge progress callback error:', str(exc), flush=True)
            return combined

        payloads = [
            self._payload(
                source,
                language_id,
                test['input'],
                test['output'],
                time_limit,
                memory_limit
            )
            for test in tests
        ]

        # Judge0 hỗ trợ tạo và truy vấn nhiều submission trong một HTTP
        # request. Chia lô tối đa 20 test để phù hợp giới hạn mặc định.
        tokens = []
        batch_create_supported = True
        for first in range(0, len(payloads), 20):
            chunk = payloads[first:first + 20]
            created = self._create_submissions_batch(chunk)

            if created is None:
                batch_create_supported = False
                break

            tokens.extend(created)

        # Nếu Batch API lỗi giữa các chunk, giữ token đã tạo thành công
        # và chỉ tạo riêng những test còn thiếu, tránh chấm trùng.
        if not batch_create_supported:
            first_missing = len(tokens)
            missing_tests = tests[first_missing:]
            tokens.extend([None] * len(missing_tests))

            if missing_tests:
                workers = min(8, len(missing_tests))
                with ThreadPoolExecutor(max_workers=workers) as executor:
                    futures = {
                        executor.submit(
                            self._create_submission,
                            source,
                            language_id,
                            test['input'],
                            test['output'],
                            time_limit,
                            memory_limit
                        ): first_missing + i
                        for i, test in enumerate(missing_tests)
                    }
                    for future in as_completed(futures):
                        tokens[futures[future]] = future.result()

        results = [None] * len(tokens)
        pending = set(range(len(tokens)))
        deadline = time.monotonic() + max(5, float(max_wait_seconds))
        errors = [0] * len(tokens)
        # Giãn poll để không vượt giới hạn 300 request/phút của provider.
        delay = 2.5
        batch_get_supported = True

        while pending and time.monotonic() < deadline:
            # Poll theo từng nhóm <=20 token, thay vì một GET riêng cho
            # từng test ở mỗi vòng lặp.
            pending_list = sorted(pending)
            chunks = [
                pending_list[i:i + 20]
                for i in range(0, len(pending_list), 20)
            ]

            fallback_chunks = []

            if batch_get_supported:
                # Poll các nhóm <=20 token đồng thời. Trước đây mỗi nhóm
                # phải chờ nhóm trước xong mới được hỏi, làm tăng độ trễ
                # rõ rệt khi bài có nhiều hơn 20 test.
                with ThreadPoolExecutor(
                    max_workers=min(4, len(chunks))
                ) as executor:
                    futures = {
                        executor.submit(
                            self._get_submissions_batch,
                            [tokens[i] for i in chunk_indices]
                        ): chunk_indices
                        for chunk_indices in chunks
                    }

                    for future in as_completed(futures):
                        chunk_indices = futures[future]
                        try:
                            batch_data = future.result()
                        except JudgeError as exc:
                            for i in chunk_indices:
                                errors[i] += 1
                                if errors[i] >= 5:
                                    results[i] = {
                                        'status': 'Judge Unavailable',
                                        'message': str(exc)
                                    }
                                    pending.discard(i)
                            continue

                        if batch_data is None:
                            # Judge0 fork không hỗ trợ GET batch.
                            batch_get_supported = False
                            fallback_chunks.append(chunk_indices)
                            continue

                        by_token = {
                            item.get('token'): item
                            for item in batch_data
                            if isinstance(item, dict) and item.get('token')
                        }

                        chunk_tokens = [tokens[i] for i in chunk_indices]
                        ordered_data = [
                            by_token.get(token)
                            for token in chunk_tokens
                        ]

                        for i, data in zip(chunk_indices, ordered_data):
                            if data is None:
                                errors[i] += 1
                                if errors[i] >= 5:
                                    results[i] = {
                                        'status': 'Judge Unavailable',
                                        'message': 'Judge0 không trả kết quả cho test này.'
                                    }
                                    pending.discard(i)
                                continue

                            result = self._format_result(data)
                            errors[i] = 0
                            if result['status'] not in ('In Queue', 'Processing'):
                                results[i] = result
                                pending.discard(i)
            else:
                fallback_chunks = chunks

            # Fallback cho Judge0 không hỗ trợ GET batch.
            for chunk_indices in fallback_chunks:
                with ThreadPoolExecutor(
                    max_workers=min(8, len(chunk_indices))
                ) as executor:
                    futures = {
                        executor.submit(
                            self._get_submission,
                            tokens[i]
                        ): i
                        for i in chunk_indices
                        if i in pending
                    }
                    for future in as_completed(futures):
                        i = futures[future]
                        try:
                            result = future.result()
                            errors[i] = 0
                            if result['status'] not in ('In Queue', 'Processing'):
                                results[i] = result
                                pending.discard(i)
                        except JudgeError as exc:
                            errors[i] += 1
                            if errors[i] >= 5:
                                results[i] = {
                                    'status': 'Judge Unavailable',
                                    'message': str(exc)
                                }
                                pending.discard(i)

            if progress_callback:
                try:
                    progress_callback(list(results))
                except Exception as exc:
                    print('Judge progress callback error:', str(exc), flush=True)

            if pending:
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(delay, remaining))
                delay = min(delay * 1.3, 5.0)

        # Không để một test ở trạng thái None vô thời hạn nếu Judge0 treo.
        for i in pending:
            results[i] = {
                'status': 'Judge Timeout',
                'message': 'Judge0 không trả kết quả trong thời gian chờ cho phép.'
            }

        if progress_callback:
            try:
                progress_callback(list(results))
            except Exception as exc:
                print('Judge progress callback error:', str(exc), flush=True)

        # Locally compare outputs that the provider refuses to accept as
        # expected_output (>100 KB or containing NUL characters).
        for i, test in enumerate(tests):
            expected = test.get('output')
            if expected is None:
                continue
            expected_bytes = expected.encode('utf-8') if isinstance(expected, str) else bytes(expected)
            if len(expected_bytes) <= 100 * 1024 and b'\\x00' not in expected_bytes:
                continue

            result = results[i] or {}
            if result.get('status') != 'Accepted':
                continue

            actual = result.get('stdout') or ''
            expected_text = expected if isinstance(expected, str) else expected.decode('utf-8', errors='replace')

            def normalize_output(value):
                value = value.replace('\\r\\n', '\\n').replace('\\r', '\\n')
                return '\\n'.join(line.rstrip() for line in value.split('\\n')).rstrip()

            if normalize_output(actual) != normalize_output(expected_text):
                result['status'] = 'Wrong Answer'
                result['message'] = 'Kết quả đầu ra không khớp đáp án chuẩn.'

        if progress_callback:
            try:
                progress_callback(list(results))
            except Exception as exc:
                print('Judge progress callback error:', str(exc), flush=True)

        return results
