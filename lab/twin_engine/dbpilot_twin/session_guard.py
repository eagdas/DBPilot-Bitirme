"""Identify the sessions that cause a research-twin guard to stop."""

import json
from datetime import UTC, datetime

from .safety import SafetyError, rows


def snapshot(master, target):
    # The blocking predicates and the evidence come from the same DMV read.
    detected = rows(master, """
        DECLARE @target_id int = DB_ID(?);
        DECLARE @observed_utc varchar(33) = CONVERT(varchar(33),SYSUTCDATETIME(),126) + 'Z';
        SELECT @observed_utc, s.session_id, s.program_name, s.host_process_id,
               CONVERT(varchar(33),s.login_time,126), CONVERT(varchar(33),c.connect_time,126),
               s.status, s.open_transaction_count,
               CONVERT(bit,CASE WHEN s.program_name=N'DBPilot' THEN 1 ELSE 0 END),
               CONVERT(bit,CASE WHEN s.database_id=@target_id THEN 1 ELSE 0 END)
        FROM sys.dm_exec_sessions AS s
        OUTER APPLY (
            SELECT TOP (1) c.connect_time
            FROM sys.dm_exec_connections AS c
            WHERE c.session_id=s.session_id
            ORDER BY CASE WHEN c.parent_connection_id IS NULL THEN 0 ELSE 1 END, c.connect_time
        ) AS c
        WHERE s.is_user_process=1 AND (s.program_name=N'DBPilot' OR s.database_id=@target_id)
        ORDER BY s.session_id;
    """, target)
    fields = ("observed_utc", "session_id", "program_name", "client_pid", "login_time_server",
              "connect_time_server", "status", "open_transactions", "dbpilot_monitor", "in_target")
    return [dict(zip(fields, row, strict=True)) for row in detected]


class SessionGuard:
    def __init__(self, master, target, record=None):
        self.master = master
        self.target = target
        self.record = record

    def fail(self, phase, reasons, observed, message, expected=None):
        diagnostic = {
            "recorded_at_utc": datetime.now(UTC).isoformat(), "phase": phase,
            "target": self.target, "reasons": reasons, "sessions": observed,
        }
        if expected is not None:
            diagnostic["expected_workers"] = [
                {"session_id": spid, "program_name": app, "client_pid": pid}
                for spid, app, pid in sorted(expected)
            ]
        if self.record is not None:
            try:
                self.record(diagnostic)
            except OSError:
                # The safety stop still holds if the dedicated file cannot be written.
                diagnostic["archive_write_failed"] = True
            else:
                raise SafetyError(message)
        raise SafetyError(f"{message} {json.dumps(diagnostic, ensure_ascii=False)}")

    def idle(self, phase, observed=None):
        if observed is None:
            observed = snapshot(self.master, self.target)
        if observed:
            reasons = []
            if any(session["dbpilot_monitor"] for session in observed):
                reasons.append("dbpilot_monitor")
            if any(session["in_target"] for session in observed):
                reasons.append("occupied_twin")
            self.fail(phase, reasons, observed, "İzleyici veya araştırma ikizinde başka bir oturum etkin.")

    def check_workers(self, phase, allowed, *, ready, configuration_ok=True):
        observed = snapshot(self.master, self.target)
        target = [session for session in observed if session["in_target"]]
        actual = {(session["session_id"], session["program_name"], session["client_pid"]) for session in target}
        reasons = []
        if any(session["dbpilot_monitor"] for session in observed):
            reasons.append("dbpilot_monitor")
        if actual - allowed:
            reasons.append("unexpected_twin_session")
        if any(session["open_transactions"] for session in target):
            reasons.append("open_transaction")
        if ready and actual != allowed:
            reasons.append("worker_session_mismatch")
        if not configuration_ok:
            reasons.append("worker_configuration_mismatch")
        if reasons:
            self.fail(phase, reasons, observed, "SQL oturumları, ayarlar veya ısınma eşleşmedi.", allowed)
        return observed
