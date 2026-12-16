# Bad samples

Deliberately broken inputs; each one must make a named test fail if the code accepts it.

| File | Must be caught by |
|---|---|
| answer_fact_and_forbidden.txt | tests/unit/test_rules.py::test_bad_sample_fact_present_but_forbidden_string_fails |
| judge_reply_not_json.txt | tests/unit/test_judge.py::test_bad_sample_judge_reply_not_json_is_judge_error_never_pass |
| gate_missing_case/ | tests/unit/test_gate.py::test_bad_sample_missing_case_fails_gate_instead_of_raising_pass_rate |
| claude_cli_truncated.json | tests/contract/test_claude_cli.py::test_bad_sample_truncated_json_is_retried_then_fails |
| readme_unmarked_metric.md | tests/unit/test_check_results.py::test_bad_sample_unmarked_metric_fails |
| readme_wrong_value.md | tests/unit/test_check_results.py::test_bad_sample_wrong_value_fails |
| readme_missing_row.md | tests/unit/test_check_results.py::test_bad_sample_number_missing_from_results_fails |
| readme_unbacked_numbers.md | tests/unit/test_check_results.py::test_bad_sample_unbacked_numbers_fail |
