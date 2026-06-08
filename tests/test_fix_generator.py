import pytest

from agents.fix_generator import FixGeneratorAgent
from core.state import ErrorSignature, PipelineRun, TriageResult


class FailingAI:
    async def generate(self, *args, **kwargs):
        raise RuntimeError("quota exhausted")


@pytest.mark.asyncio
async def test_python_valueerror_fallback_generates_patch():
    run = PipelineRun(
        platform="gitlab",
        repo_full_name="kashish2210/adf_loaner_request",
    )
    run.error_signature = ErrorSignature(
        error_type="ValueError",
        error_message="ValueError: invalid literal for int() with base 10: 'abc'",
        file_path="/builds/kashish2210/adf_loaner_request/app.py",
        line_number=4,
        language="python",
    )
    run.triage_result = TriageResult(
        category="runtime",
        root_cause="non-numeric input passed to int()",
        suggested_approach="handle ValueError",
    )

    fix = await FixGeneratorAgent(FailingAI()).generate(run)

    assert fix.ai_provider == "fallback"
    assert fix.files_modified == ["app.py"]
    assert "--- a/app.py" in fix.patch_diff
    assert "except ValueError:" in fix.patch_diff
