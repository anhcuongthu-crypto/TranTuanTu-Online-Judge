from oj.job_queue import _build_progress_details


def _problem(mode):
    problem = {
        "total_score": 10,
        "subtasks": [
            {
                "id": "sub1",
                "name": "Subtask 1",
                "score": 10,
                "tests": [
                    {"input": "1", "output": "1"},
                    {"input": "2", "output": "2"},
                ],
            }
        ],
    }
    if mode is not None:
        problem["scoring_mode"] = mode
    return problem


def test_vnoi_subtask_awards_zero_when_any_test_fails():
    details, score, completed, total = _build_progress_details(
        _problem("subtask"),
        [{"status": "Accepted"}, {"status": "Wrong Answer"}],
    )

    assert score == 0
    assert details[0]["score"] == 0
    assert details[0]["max_score"] == 10
    assert details[0]["passed"] is False
    assert completed == total == 2


def test_vnoi_subtask_awards_full_score_when_all_tests_pass():
    details, score, _, _ = _build_progress_details(
        _problem("subtask"),
        [{"status": "Accepted"}, {"status": "Accepted"}],
    )

    assert score == 10
    assert details[0]["score"] == 10
    assert details[0]["passed"] is True


def test_legacy_test_scoring_can_be_selected_explicitly():
    details, score, _, _ = _build_progress_details(
        _problem("test"),
        [{"status": "Accepted"}, {"status": "Wrong Answer"}],
    )

    assert score == 5
    assert details[0]["score"] == 5


def test_vnoi_subtask_scoring_is_the_default():
    details, score, _, _ = _build_progress_details(
        _problem(None),
        [{"status": "Accepted"}, {"status": "Wrong Answer"}],
    )

    assert score == 0
    assert details[0]["passed"] is False
