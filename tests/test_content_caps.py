"""Regression tests for content-mode byte-size caps.

A broad ``grep`` with ``output_mode="content"`` over files containing very long
single lines (e.g. minified files or single-line JSON logs) previously produced
multi-megabyte payloads, because only the entry *count* was capped, never the
per-match or total *byte* size. These tests lock in the byte caps.
"""

import asyncio

import pytest

from amplifier_module_tool_search.grep import GrepTool


def _run(tool: GrepTool, input: dict):
    return asyncio.run(tool.execute(input))


def _content_bytes(output: dict) -> int:
    return sum(len(r.get("content", "").encode("utf-8")) for r in output.get("results", []))


@pytest.fixture
def giant_line_repo(tmp_path):
    """Create files whose matching lines are enormous single lines."""
    needle = "NEEDLE"
    # 10 files, each a single ~500KB line containing the needle.
    for i in range(10):
        line = "x" * 500_000 + needle + "y" * 500_000
        (tmp_path / f"blob_{i}.txt").write_text(line + "\n")
    return tmp_path


def test_per_match_content_is_truncated(giant_line_repo):
    tool = GrepTool({"working_dir": str(giant_line_repo)})
    result = _run(tool, {"pattern": "NEEDLE", "output_mode": "content", "path": str(giant_line_repo)})
    assert result.success
    output = result.output
    # Every returned content field must be bounded by the per-match cap
    # (plus a small allowance for the truncation marker).
    for r in output["results"]:
        assert len(r["content"].encode("utf-8")) <= tool.max_content_length + 64
    assert output.get("content_truncated") is True


def test_total_payload_is_bounded(giant_line_repo):
    tool = GrepTool({"working_dir": str(giant_line_repo)})
    result = _run(tool, {"pattern": "NEEDLE", "output_mode": "content", "path": str(giant_line_repo)})
    assert result.success
    # Total content bytes must stay well under the ~10MB blowup we saw in prod.
    assert _content_bytes(result.output) <= tool.max_total_payload_bytes + tool.max_content_length


def test_small_matches_are_untouched(tmp_path):
    (tmp_path / "a.txt").write_text("hello NEEDLE world\nanother NEEDLE here\n")
    tool = GrepTool({"working_dir": str(tmp_path)})
    result = _run(tool, {"pattern": "NEEDLE", "output_mode": "content", "path": str(tmp_path)})
    assert result.success
    output = result.output
    assert output.get("content_truncated") is None
    assert output.get("payload_capped") is None
    contents = {r["content"] for r in output["results"]}
    assert "hello NEEDLE world" in contents


def test_caps_disabled_when_zero(giant_line_repo):
    tool = GrepTool({"working_dir": str(giant_line_repo), "max_content_length": 0, "max_total_payload_bytes": 0})
    result = _run(tool, {"pattern": "NEEDLE", "output_mode": "content", "path": str(giant_line_repo)})
    assert result.success
    # With caps disabled, at least one full-size line comes back untruncated.
    assert any(len(r["content"].encode("utf-8")) > 900_000 for r in result.output["results"])
