from agents.log_parser import LogParserAgent


def test_quick_parse_gitlab_python_trace():
    log = """
2026-05-25T04:09:32.464919Z 01O \x1b[32;1m$ python -c "raise ValueError('Demo failure for PatchPilot')"\x1b[0;m
2026-05-25T04:09:32.477777Z 01E Traceback (most recent call last):
2026-05-25T04:09:32.477781Z 01E   File "<string>", line 1, in <module>
2026-05-25T04:09:32.477782Z 01E ValueError: Demo failure for PatchPilot
2026-05-25T04:09:33.088090Z 00O \x1b[31;1mERROR: Job failed: exit code 1\x1b[0;m
"""

    parser = LogParserAgent(ai=None)
    normalized = parser._normalize_log(log)
    result = parser._quick_parse(normalized)

    assert result["error_type"] == "ValueError"
    assert result["error_message"] == "ValueError: Demo failure for PatchPilot"
    assert result["file_path"] == "<string>"
    assert result["line_number"] == 1
    assert result["exit_code"] == 1
    assert result["language"] == "python"
