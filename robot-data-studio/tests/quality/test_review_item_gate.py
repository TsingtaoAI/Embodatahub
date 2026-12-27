from robot_data_studio.projects.decision_gate import pending_review_item_ids


def test_review_items_block_until_current_identity_is_cited() -> None:
    current = [{"item_id": "event:result-v1:event-1"}]

    assert pending_review_item_ids(current) == ("event:result-v1:event-1",)
    assert pending_review_item_ids(current, ["event:old-version:event-1"]) == (
        "event:result-v1:event-1",
    )
    assert pending_review_item_ids(current, ["event:result-v1:event-1"]) == ()


def test_new_result_version_creates_a_new_pending_item_identity() -> None:
    old = [{"item_id": "finding:result-v1:0"}]
    new = [{"item_id": "finding:result-v2:0"}]

    assert pending_review_item_ids(old, ["finding:result-v1:0"]) == ()
    assert pending_review_item_ids(new, ["finding:result-v1:0"]) == (
        "finding:result-v2:0",
    )
