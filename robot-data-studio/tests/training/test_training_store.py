"""训练任务索引与状态机的测试。"""

import json
from pathlib import Path

import pytest

from robot_data_studio.training.models import (
    TrainingJob,
    TrainingSpec,
    TrainingTransitionError,
)
from robot_data_studio.training.store import TrainingJobStore, touch, transition


def make_job(job_id: str = "job-1", state: str = "pending") -> TrainingJob:
    return TrainingJob(
        id=job_id,
        spec=TrainingSpec(
            config_id="robotwin_local_lora50",
            run_name="rds_smoke",
            gpu_indexes=[1, 2],
            max_steps=20,
        ),
        project_ids=["abc123"],
        state=state,
        run_dir=f"/data/mashideng/lbvla_out/rds_{job_id}",
    )


def test_load_returns_empty_when_file_is_missing(tmp_path: Path) -> None:
    assert TrainingJobStore(tmp_path / "jobs.json").load() == []


def test_load_returns_empty_on_corrupt_json(tmp_path: Path) -> None:
    """索引坏了不能让整个训练页打不开 —— 降级成空列表, 对账会把 run_dir 扫回来。"""

    path = tmp_path / "jobs.json"
    path.write_text('{"not": "a list"', encoding="utf-8")

    assert TrainingJobStore(path).load() == []


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    store = TrainingJobStore(tmp_path / "nested" / "jobs.json")
    job = make_job()
    job = touch(job, last_step=7, last_loss=0.42, checkpoints=[])

    store.save([job])
    restored = store.load()

    assert len(restored) == 1
    assert restored[0].id == "job-1"
    assert restored[0].spec.gpu_indexes == [1, 2]
    assert restored[0].last_step == 7
    assert restored[0].last_loss == pytest.approx(0.42)
    assert restored[0].run_dir == "/data/mashideng/lbvla_out/rds_job-1"


def test_save_is_atomic_and_leaves_no_temp_file(tmp_path: Path) -> None:
    store = TrainingJobStore(tmp_path / "jobs.json")

    store.save([make_job()])

    assert store.path.is_file()
    assert list(tmp_path.glob("*.tmp")) == []


def test_upsert_inserts_then_replaces(tmp_path: Path) -> None:
    store = TrainingJobStore(tmp_path / "jobs.json")

    store.upsert(make_job("job-1"))
    store.upsert(make_job("job-2"))
    store.upsert(touch(make_job("job-1"), last_step=99))

    jobs = store.load()
    assert [job.id for job in jobs] == ["job-1", "job-2"]
    assert jobs[0].last_step == 99


def test_get_returns_none_for_unknown_id(tmp_path: Path) -> None:
    store = TrainingJobStore(tmp_path / "jobs.json")
    store.save([make_job()])

    assert store.get("nope") is None
    assert store.get("job-1") is not None


def test_delete_reports_whether_anything_went_away(tmp_path: Path) -> None:
    store = TrainingJobStore(tmp_path / "jobs.json")
    store.save([make_job("job-1")])

    assert store.delete("job-2") is False
    assert store.delete("job-1") is True
    assert store.load() == []


def test_happy_path_transitions() -> None:
    job = make_job()

    job = transition(job, "launching", pid=4242, pgid=4242)
    job = transition(job, "running", boot_id="boot-a")
    job = transition(job, "succeeded", exit_code=0)

    assert job.state == "succeeded"
    assert job.pid == 4242
    assert job.boot_id == "boot-a"
    assert job.exit_code == 0


def test_done_arriving_before_the_process_exits_is_still_succeeded() -> None:
    job = transition(transition(make_job(), "launching"), "running")

    job = transition(job, "succeeded", exit_code=0, last_step=20)

    assert job.state == "succeeded"
    assert job.last_step == 20


def test_lost_is_reachable_from_a_running_job() -> None:
    job = transition(transition(make_job(), "launching"), "running")

    assert transition(job, "lost", error="进程消失且没有 DONE").state == "lost"


def test_illegal_transition_raises() -> None:
    job = transition(transition(make_job(), "launching"), "running")

    with pytest.raises(TrainingTransitionError, match="running.*pending"):
        transition(job, "pending")


def test_terminal_states_accept_nothing_further() -> None:
    job = transition(make_job(), "launching")

    for terminal in ("succeeded", "failed", "stopped"):
        finished = transition(job, terminal)
        assert finished.is_terminal
        with pytest.raises(TrainingTransitionError):
            transition(finished, "running")


def test_same_state_transition_is_an_idempotent_field_update() -> None:
    """对账线程一分钟能写同一状态几十次 —— 那不是错误。"""

    job = transition(transition(make_job(), "launching"), "running")

    again = transition(job, "running", last_step=11)

    assert again.state == "running"
    assert again.last_step == 11


def test_touch_updates_a_terminal_job_without_moving_it() -> None:
    """任务跑完了, ckpt 列表和日志偏移还会继续被扫 —— touch 就是给这个用的。"""

    job = transition(transition(make_job(), "launching"), "running")
    job = transition(job, "succeeded", exit_code=0)

    job = touch(job, log_offset=8192)

    assert job.state == "succeeded"
    assert job.log_offset == 8192


def test_saved_payload_is_human_readable_json(tmp_path: Path) -> None:
    store = TrainingJobStore(tmp_path / "jobs.json")

    store.save([make_job()])

    payload = json.loads(store.path.read_text(encoding="utf-8"))
    assert isinstance(payload, list)
    assert payload[0]["state"] == "pending"
