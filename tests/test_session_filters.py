import json
import subprocess
import textwrap


def run_node(script: str) -> dict:
    result = subprocess.run(
        ["node", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def test_session_filters_apply_method_user_device_and_search():
    script = textwrap.dedent(
        """
        const { applySessionFilters, sessionFilterOptions, sessionFilterSummary } = require("./web/session_filters.js");
        const sessions = [
          { user: "Ana", device: "Chrome", client: "Web", title: "Matrix", subtitle: "Movie", detail: "H264 - 1080p", isTranscoding: false, paused: false },
          { user: "Bob", device: "TV", client: "Android TV", title: "Dune", subtitle: "Movie", detail: "HEVC - 4K", isTranscoding: true, paused: true },
          { user: "Ana", device: "TV", client: "Jellyfin", title: "Frieren", subtitle: "S01E02", detail: "AV1 - 1080p", isTranscoding: false, paused: false },
        ];
        const filtered = applySessionFilters(sessions, { method: "direct", user: "Ana", device: "TV", query: "frieren" });
        const options = sessionFilterOptions(sessions);
        const summary = sessionFilterSummary(sessions, filtered);
        console.log(JSON.stringify({ filtered, options, summary }));
        """
    )

    data = run_node(script)

    assert [session["title"] for session in data["filtered"]] == ["Frieren"]
    assert data["options"]["users"] == ["Ana", "Bob"]
    assert data["options"]["devices"] == ["Chrome", "TV"]
    assert data["summary"] == {
        "total": 3,
        "visible": 1,
        "direct": 2,
        "transcoding": 1,
        "paused": 1,
    }
