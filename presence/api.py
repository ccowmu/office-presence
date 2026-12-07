"""HTTP API for the bot and for Prometheus."""

import re
import time

import flask

from .feeds import normalize_mac
from .service import Service
from .text import duration, format_gear, format_plain

FAILURE = ("failure", 400)
_NICK = re.compile(r"^[A-Za-z0-9._=/-]{1,64}$")  # Matrix localpart characters


def _metrics(service: Service) -> str:
    snap = service.snapshot()
    lines = [
        "# HELP office_presence_members Registered members in the office.",
        "# TYPE office_presence_members gauge",
        f"office_presence_members {len(snap.members)}",
        "# HELP office_presence_others Estimated unregistered people in the office.",
        "# TYPE office_presence_others gauge",
        f"office_presence_others {snap.others}",
        "# HELP office_presence_stale 1 when no presence feed is fresh.",
        "# TYPE office_presence_stale gauge",
        f"office_presence_stale {int(snap.stale)}",
        "# HELP office_presence_devices Devices with an open session.",
        "# TYPE office_presence_devices gauge",
        f"office_presence_devices {snap.devices}",
        "# HELP office_presence_gear_online Club gear devices online.",
        "# TYPE office_presence_gear_online gauge",
        f"office_presence_gear_online {len(snap.gear_online)}",
        "# HELP office_presence_gear_offline Club gear devices offline.",
        "# TYPE office_presence_gear_offline gauge",
        f"office_presence_gear_offline {len(snap.gear_offline)}",
        "# HELP office_presence_poll_errors_total Failed polls.",
        "# TYPE office_presence_poll_errors_total counter",
        f"office_presence_poll_errors_total {service.errors}",
        "# HELP office_presence_bad_feeds Feed files that cannot be read.",
        "# TYPE office_presence_bad_feeds gauge",
        f"office_presence_bad_feeds {len(service.bad_feeds)}",
        "# HELP office_presence_feed_last_update_timestamp_seconds Time of the last push.",
        "# TYPE office_presence_feed_last_update_timestamp_seconds gauge",
    ]
    lines += [
        f'office_presence_feed_last_update_timestamp_seconds{{feed="{name}"}} {updated:.0f}'
        for name, _, updated in snap.sources
    ]
    if snap.estimate is not None:
        lines += [
            "# HELP office_presence_people_estimate Estimated people in the office.",
            "# TYPE office_presence_people_estimate gauge",
            f"office_presence_people_estimate {snap.estimate.value:.2f}",
        ]
    lines += [
        "# HELP office_presence_corrections_total Counts that people sent.",
        "# TYPE office_presence_corrections_total counter",
        f"office_presence_corrections_total {service.corrections()}",
        "# HELP office_presence_model_sigma Spread of the estimate in people.",
        "# TYPE office_presence_model_sigma gauge",
        f"office_presence_model_sigma {service.sigma:.3f}",
    ]
    if service.last_poll is not None:
        lines += [
            "# HELP office_presence_last_poll_timestamp_seconds Time of the last good poll.",
            "# TYPE office_presence_last_poll_timestamp_seconds gauge",
            f"office_presence_last_poll_timestamp_seconds {service.last_poll:.0f}",
        ]
    if snap.motion_last is not None:
        lines += [
            "# HELP office_presence_motion_last_timestamp_seconds Time of the last motion.",
            "# TYPE office_presence_motion_last_timestamp_seconds gauge",
            f"office_presence_motion_last_timestamp_seconds {snap.motion_last:.0f}",
        ]
    return "\n".join(lines) + "\n"


def create_app(service: Service) -> flask.Flask:
    app = flask.Flask(__name__)

    def form_mac_nick():
        mac = normalize_mac(flask.request.form.get("mac", ""))
        nick = flask.request.form.get("nick", "")
        return mac, nick if _NICK.match(nick) else None

    @app.get("/plain")
    def plain():
        return format_plain(service.snapshot(), time.time())

    @app.get("/gear")
    def gear():
        return format_gear(service.snapshot(), time.time())

    @app.get("/json")
    def as_json():
        snap, now = service.snapshot(), time.time()
        return flask.jsonify(
            stale=snap.stale,
            updated=snap.updated,
            members=[
                {"nick": n, "arrived": int(t), "duration": duration(now - t)}
                for n, t in snap.members
            ],
            others=snap.others,
            estimate=(
                {
                    "value": round(snap.estimate.value, 2),
                    "low": snap.estimate.low,
                    "high": snap.estimate.high,
                }
                if snap.estimate
                else None
            ),
            features=snap.features,
            weights={k: round(v, 3) for k, v in service.weights.items()},
            gear={"online": snap.gear_online, "offline": snap.gear_offline},
            motion_last=snap.motion_last,
            sources=[{"name": n, "kind": k, "updated": int(u)} for n, k, u in snap.sources],
        )

    @app.post("/reg")
    def reg():
        mac, nick = form_mac_nick()
        if mac and nick and mac not in service.reserved and service.registry.register(mac, nick):
            service.poll_once()
            return "success"
        return FAILURE

    @app.post("/dereg")
    def dereg():
        mac, nick = form_mac_nick()
        if mac and nick and service.registry.deregister(mac, nick):
            service.poll_once()
            return "success"
        return "failure"

    @app.post("/list")
    def list_macs():
        _, nick = form_mac_nick()
        macs = service.registry.macs_for(nick) if nick else []
        return flask.jsonify(macs) if macs else FAILURE

    @app.post("/count")
    def count():
        _, nick = form_mac_nick()
        raw = flask.request.form.get("count", "")
        if not nick or not raw.isdigit() or int(raw) > 100:
            return FAILURE
        result = service.correct(nick, int(raw))
        if result == "blind":
            return "I can't see the office right now, so I can't learn from that.", 409
        if result == "wait":
            return "Thanks, but one correction each 10 minutes is enough.", 429
        return "Thanks. " + format_plain(service.snapshot(), time.time())

    @app.get("/health")
    def health():
        fresh = service.last_poll is not None and time.time() - service.last_poll < 60
        ok = fresh and not service.snapshot().stale
        return ("ok", 200) if ok else ("stale", 503)

    @app.get("/metrics")
    def metrics():
        return flask.Response(_metrics(service), mimetype="text/plain; version=0.0.4")

    return app
