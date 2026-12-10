from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import perf_counter_ns

from ..profiles import LAB
from ..results import error_info
from ..safety import OWNER_PROPERTY, SCIENCE_TWINS, SafetyError, execute, require_owner, value
from ..scenario import capture
from .runner import GUARD, statement


def expect_error(action, condition):
    started = perf_counter_ns()
    try:
        action()
    except Exception as error:
        info = error_info(error)
        if not condition(info):
            raise
        return {**info, "elapsed_ms": (perf_counter_ns() - started) / 1e6}
    raise SafetyError("Beklenen hata oluşmadı.")


def fault_probes(lab, owner, targets=SCIENCE_TWINS):
    target = targets[LAB.source][0]
    before = capture(lab, LAB, target)
    proof = {}
    with lab.session(target) as connection:
        require_owner(connection, target, owner)
        proof["wrong_owner"] = expect_error(
            lambda: statement(connection, GUARD + "UPDATE dbo.Orders SET OrderStatus=OrderStatus WHERE OrderId=10001;",
                              (target.value, OWNER_PROPERTY, "wrong-owner"), False),
            lambda info: "(51051)" in info["error"],
        )
        connection.timeout = 1
        proof["query_timeout"] = expect_error(lambda: execute(connection, "WAITFOR DELAY '00:00:03';"), lambda info: info["timeout"])
        connection.timeout = 20
        if value(connection, "SELECT @@TRANCOUNT") != 0:
            raise SafetyError("Zaman aşımı oturumunda işlem açık kaldı.")

    with lab.session(target) as owner_conn, lab.session(target) as blocked:
        require_owner(owner_conn, target, owner)
        require_owner(blocked, target, owner)
        execute(owner_conn, "BEGIN TRANSACTION; UPDATE dbo.Orders SET OrderStatus=OrderStatus WHERE OrderId=10001;")
        try:
            execute(blocked, "SET LOCK_TIMEOUT 350;")
            proof["lock_timeout"] = expect_error(
                lambda: value(blocked, "SELECT OrderId FROM dbo.Orders WITH (UPDLOCK) WHERE OrderId=10001"),
                lambda info: "(1222)" in info["error"],
            )
        finally:
            execute(owner_conn, "IF XACT_STATE()<>0 ROLLBACK TRANSACTION;")

    ready = Barrier(2, timeout=10)

    def blocked_update(order):
        with lab.session(target) as connection:
            require_owner(connection, target, owner)
            execute(connection, "SET LOCK_TIMEOUT 12000; BEGIN TRANSACTION;")
            try:
                execute(connection, "UPDATE dbo.Orders SET OrderStatus=OrderStatus WHERE OrderId=?", order[0])
                ready.wait()
                try:
                    execute(connection, "UPDATE dbo.Orders SET OrderStatus=OrderStatus WHERE OrderId=?", order[1])
                except Exception as error:
                    return error_info(error)
                return None
            finally:
                execute(connection, "IF XACT_STATE()<>0 ROLLBACK TRANSACTION;")

    with ThreadPoolExecutor(max_workers=2) as pool:
        deadlock = list(pool.map(blocked_update, ((10001, 15000), (15000, 10001))))
    if sum(item is None for item in deadlock) != 1 or not any(item and "(1205)" in item["error"] for item in deadlock):
        raise SafetyError(f"Beklenen iki oturumlu deadlock sonucu oluşmadı: {deadlock}")
    proof["deadlock"] = deadlock
    proof["initial_final_equal"] = capture(lab, LAB, target) == before
    if not proof["initial_final_equal"]:
        raise SafetyError("Hata yoklaması ikiz verisini değiştirdi.")
    return proof
