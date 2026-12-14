"""The Tracker's tools on the app's MCP: registration only (docs/dev/APP_MCP.md "Tracker").

The tools live with their feature, under the gate that feature ships under:

* the Tracker's replay data (``tracker/mcp/data_tools.py``), while the Tracker (gate ``nucleome``) is on;
* Combo Video (``tracker/video/combo_video/mcp_tools.py``), while Combo Video (gate ``combo_video``) is on too;
* the coach's analyses (``randall/coach/mcp_tools.py``), while the coach (gate ``randall``) is on; the public source
  drop leaves the coach out, and this then lists nothing of it.

A gate's family is imported only behind ``gates.enabled`` (tests/backend/test_stable_build_imports.py), and is
neither listed nor callable while its gate is closed. Each family returns a plain dict (pictures under
``_images``) or raises ValueError; this module makes those MCP results. Slow calls go through calls.run (45 s,
then a job id) like every other tool.
"""
from core import gates

from . import calls, content


def families():
    """The tool families whose features are on, read at call time (a gate is an environment switch)."""
    found = []
    if gates.enabled('nucleome'):
        from tracker.mcp import data_tools
        found.append(data_tools)
    if gates.enabled('nucleome') and gates.enabled('combo_video'):
        from tracker.video.combo_video import mcp_tools as combo_video
        found.append(combo_video)
    if gates.enabled('nucleome') and gates.enabled('randall'):
        from randall.coach import mcp_tools as coach
        found.append(coach)
    return found


def listed():
    return [tool for family in families() for tool in family.TOOLS]


def instructions():
    return ' '.join(family.INSTRUCTIONS for family in families())


def _family(name):
    return next((family for family in families() if name in family.NAMES), None)


def handles(name):
    return _family(name) is not None


def _result(name, result):
    if not isinstance(result, dict):
        return content.tool_result(name, result)
    images = result.pop('_images', None) or []
    blocks = [content.text(result)]
    blocks += [{'type': 'image', 'data': image['data'], 'mimeType': image['mimeType']} for image in images]
    return {'content': blocks, 'isError': False}


def call(name, arguments, *, app):
    family = _family(name)
    if family is None:
        return content.error(f'Unknown tool {name!r}. tools/list names the tools this app offers.')

    def work():
        try:
            return _result(name, family.call(name, arguments, app=app))
        except ValueError as exc:
            return content.error(str(exc) or type(exc).__name__)
    return calls.run(name, work)


def _combo_video():
    return next((family for family in families() if hasattr(family, 'is_job')), None)


def is_job(arguments):
    """True when job_status is asked about a Combo Video render (server.py routes those here)."""
    family = _combo_video()
    job_id = arguments.get('job_id') if isinstance(arguments, dict) else None
    return family is not None and family.is_job(job_id)


def job_status(arguments):
    try:
        return _result('job_status', _combo_video().job_status(arguments))
    except ValueError as exc:
        return content.error(str(exc))
