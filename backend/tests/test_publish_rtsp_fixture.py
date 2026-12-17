"""Regression tests for scripts/publish_rtsp_fixture.py argument construction and redaction."""
from __future__ import annotations

import sys
from pathlib import Path

from scripts import publish_rtsp_fixture as pub


def test_rewrite_url_only_changes_loopback_host(tmp_path: Path) -> None:
    url = "rtsp://ff_pub:127.0.0.1_pass@127.0.0.1:8554/localhost/warehouse-test?token=localhost"
    rewritten = pub.rewrite_rtsp_url_for_docker(url)
    assert rewritten == (
        "rtsp://ff_pub:127.0.0.1_pass@host.docker.internal:8554/localhost/warehouse-test?token=localhost"
    )

    remote_url = "rtsp://user:pass@10.0.0.5:8554/cam1"
    assert pub.rewrite_rtsp_url_for_docker(remote_url) == remote_url


def test_build_docker_command_discrete_args_with_spaces(tmp_path: Path) -> None:
    spaced_dir = tmp_path / "dir with spaces"
    spaced_dir.mkdir()
    fixture = spaced_dir / "clip with spaces.mp4"
    fixture.write_bytes(b"fake")

    cmd = pub.build_docker_command(
        fixture,
        "rtsp://ff_pub:secret_pw@127.0.0.1:8554/warehouse-test",
        loop=True,
        transcode=False,
    )
    assert cmd[:4] == ["docker", "run", "--rm", "--add-host=host.docker.internal:host-gateway"]
    assert cmd[4:6] == ["-v", f"{spaced_dir.resolve()}:/work:ro"]
    assert cmd[6:10] == ["alpine:3.20", "sh", "-c", pub._STATIC_DOCKER_SH]
    assert cmd[10] == "_"
    ff_args = cmd[11:]
    assert ff_args[0] == "ffmpeg"
    assert "-stream_loop" in ff_args
    assert "/work/clip with spaces.mp4" in ff_args
    assert "rtsp://ff_pub:secret_pw@host.docker.internal:8554/warehouse-test" in ff_args
    assert "secret_pw" not in cmd[9]


def test_redact_url_and_failure_stderr(capsys) -> None:
    url = "rtsp://ff_pub:super_secret_pw@127.0.0.1:8554/warehouse-test"
    assert pub.redact_url(url) == "rtsp://***:***@127.0.0.1:8554/warehouse-test"

    rc = pub.run_publisher_command(
        [
            sys.executable,
            "-c",
            "import sys; sys.stderr.write('Error opening rtsp://ff_pub:super_secret_pw@127.0.0.1:8554/warehouse-test\\n'); sys.exit(2)",
        ],
        url,
    )
    assert rc == 2
    captured = capsys.readouterr()
    assert "super_secret_pw" not in captured.err
    assert "super_secret_pw" not in captured.out
    assert "***:***" in captured.err
