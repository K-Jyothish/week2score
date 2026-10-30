"""End-to-end API tests: upload -> review -> practice/exam -> results, plus security."""
import json
from datetime import timedelta

from app.extensions import db
from app.models import Option, Question, QuizSession

from . import pdf_factory as pf


def upload_ready(client, files):
    r = client.upload(files)
    assert r.status_code == 202, r.get_json()
    uid = r.get_json()["id"]
    d = client.get(f"/api/uploads/{uid}").get_json()
    assert d["status"] == "ready", d
    return uid, d


def start(client, uid, **kw):
    body = {"upload_id": uid, "mode": "practice"}
    body.update(kw)
    r = client.post("/api/quizzes", json=body)
    assert r.status_code == 201, r.get_json()
    return r.get_json()["id"]


def text_of(resp):
    return resp.get_data(as_text=True)


# ------------------------------------------------------------------ upload + dashboard
def test_upload_zip_dashboard_counts(client):
    z = pf.make_zip([("C/A1.pdf", pf.nptel_style("Course X: Assignment 1", n=5)),
                     ("C/A2.pdf", pf.nptel_style("Course X: Assignment 2", n=8)),
                     ("__MACOSX/C/._A1.pdf", b"x")])
    uid, d = upload_ready(client, [("course.zip", z)])
    assert d["title"] == "Course X"
    assert [(a["name"], a["question_count"]) for a in d["assignments"]] == [("Assignment 1", 5), ("Assignment 2", 8)]
    assert all(a["status"] == "ready" for a in d["assignments"])


def test_failed_upload_reports_reason(client):
    r = client.upload([("empty.zip", pf.make_zip([]))])
    d = client.get(f"/api/uploads/{r.get_json()['id']}").get_json()
    assert d["status"] == "failed" and "does not contain any PDF" in d["message"]


def test_bad_file_type_rejected_immediately(client):
    r = client.upload([("evil.exe", b"MZ")])
    assert r.status_code == 400 and "only PDF and ZIP" in r.get_json()["error"]["message"]


def test_corrupt_pdf_reported_per_file(client):
    uid, d = upload_ready(client, [("good.pdf", pf.nptel_style()), ("bad.pdf", b"%PDF-1.4 broken")])
    statuses = {f["filename"]: f["status"] for f in d["files"]}
    assert statuses["good.pdf"] == "ok" and statuses["bad.pdf"] in ("failed", "unsupported")


# ------------------------------------------------------------------ answer protection
def test_answer_key_never_sent_before_answering(client):
    uid, _ = upload_ready(client, [("w.pdf", pf.answer_line_style())])
    sid = start(client, uid)
    raw = text_of(client.get(f"/api/quizzes/{sid}"))
    data = json.loads(raw)
    for item in data["items"]:
        assert item["feedback"] is None
        assert set(item) >= {"options", "text"}
        for o in item["options"]:
            assert set(o) == {"id", "label", "text"}
    for word in ("is_correct\": true", "correct_option_ids", "explanation\":", "answer_min", "Answer: C"):
        assert word not in raw
    raw_item = text_of(client.get(f"/api/quizzes/{sid}/items/0"))
    assert "correct_option_ids" not in raw_item


def test_exam_hides_feedback_until_submit(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=3))])
    sid = start(client, uid, mode="exam")
    item = client.get(f"/api/quizzes/{sid}/items/0").get_json()
    r = client.put(f"/api/quizzes/{sid}/items/0/answer", json={"option_ids": [item["options"][0]["id"]]})
    assert r.get_json()["item"]["feedback"] is None
    assert client.post(f"/api/quizzes/{sid}/items/0/check").status_code == 403
    assert client.get(f"/api/quizzes/{sid}/results").status_code == 409
    client.post(f"/api/quizzes/{sid}/submit")
    item = client.get(f"/api/quizzes/{sid}/items/0").get_json()
    assert item["feedback"]["correct_option_ids"]


def test_practice_check_locks_question_preventing_enumeration(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=2))])
    sid = start(client, uid)
    item = client.get(f"/api/quizzes/{sid}/items/0").get_json()
    wrong = [o for o in item["options"] if o["text"] != "Item A for 1"][0]["id"]
    r = client.post(f"/api/quizzes/{sid}/items/0/check", json={"option_ids": [wrong]})
    fb = r.get_json()["item"]["feedback"]
    assert fb["is_correct"] is False and fb["explanation"]
    right = fb["correct_option_ids"][0]
    assert client.put(f"/api/quizzes/{sid}/items/0/answer", json={"option_ids": [right]}).status_code == 409
    assert client.delete(f"/api/quizzes/{sid}/items/0/answer").status_code == 409


# ------------------------------------------------------------------ evaluation
def answer_by_text(client, sid, pos, texts):
    item = client.get(f"/api/quizzes/{sid}/items/{pos}").get_json()
    ids = [o["id"] for o in item["options"] if o["text"] in texts]
    return client.post(f"/api/quizzes/{sid}/items/{pos}/check", json={"option_ids": ids}).get_json()["item"]


def test_single_multiple_and_incomplete_multiple(client):
    uid, _ = upload_ready(client, [("w.pdf", pf.answer_line_style())])
    sid = start(client, uid)
    assert answer_by_text(client, sid, 0, ["Internet service provider"])["feedback"]["is_correct"] is True
    assert answer_by_text(client, sid, 1, ["Source IP Address"])["feedback"]["is_correct"] is False  # incomplete
    assert answer_by_text(client, sid, 2, ["Tries", "Hashing", "TCAM"])["feedback"]["is_correct"] is True
    sid2 = start(client, uid)
    assert answer_by_text(client, sid2, 1, ["Source IP Address", "Protocol"])["feedback"]["is_correct"] is True
    assert answer_by_text(client, sid2, 2, ["Tries", "Hashing", "TCAM", "Guessing"])["feedback"]["is_correct"] is False


def test_single_correct_rejects_two_selections(client):
    uid, _ = upload_ready(client, [("w.pdf", pf.answer_line_style())])
    sid = start(client, uid)
    item = client.get(f"/api/quizzes/{sid}/items/0").get_json()
    r = client.put(f"/api/quizzes/{sid}/items/0/answer", json={"option_ids": [o["id"] for o in item["options"][:2]]})
    assert r.status_code == 422


def test_numeric_tolerance_and_normalisation(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.numeric_style())])
    for value, ok in [("1.475", True), (" 1.48 ", True), ("1,47", True), ("1.5", False), ("147%", False)]:
        sid = start(client, uid)
        r = client.post(f"/api/quizzes/{sid}/items/0/check", json={"value": value})
        assert r.get_json()["item"]["feedback"]["is_correct"] is ok, value
    sid = start(client, uid)
    assert client.put(f"/api/quizzes/{sid}/items/1/answer", json={"value": "sixty"}).status_code == 422
    r = client.post(f"/api/quizzes/{sid}/items/1/check", json={"value": "6.4e1"}).get_json()
    assert r["item"]["feedback"]["is_correct"] is True and r["item"]["feedback"]["correct_value"] == 64


# ------------------------------------------------------------------ shuffling
def test_option_order_stable_within_attempt_and_varies_between(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=1))])
    sid = start(client, uid)
    first = [o["text"] for o in client.get(f"/api/quizzes/{sid}/items/0").get_json()["options"]]
    for _ in range(5):
        again = [o["text"] for o in client.get(f"/api/quizzes/{sid}").get_json()["items"][0]["options"]]
        assert again == first
    orders = {tuple(o["text"] for o in client.get(f"/api/quizzes/{start(client, uid)}/items/0").get_json()["options"])
              for _ in range(25)}
    assert len(orders) > 3  # 24 possible orders; new attempts get new arrangements
    labels = [o["label"] for o in client.get(f"/api/quizzes/{sid}/items/0").get_json()["options"]]
    assert labels == ["A", "B", "C", "D"]  # display letters always A-D, original letters not exposed


def test_correct_mapping_survives_shuffle(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=1))])
    for _ in range(10):
        sid = start(client, uid)
        item = answer_by_text(client, sid, 0, ["Item A for 1"])
        assert item["feedback"]["is_correct"] is True
        shown = {o["id"]: o["label"] for o in item["options"]}
        assert item["feedback"]["correct_labels"] == [shown[item["feedback"]["correct_option_ids"][0]]]


def test_all_of_the_above_pinned_and_letter_reference_rewritten(client):
    uid, _ = upload_ready(client, [("m.pdf", pf.mixed_style())])
    review = client.get(f"/api/uploads/{uid}/review").get_json()
    qs = review["assignments"][0]["questions"]
    q2 = qs[1]
    assert q2["status"] == "missing_answer" and not q2["playable"]
    seen_refs = set()
    for _ in range(12):
        sid = start(client, uid)
        state = client.get(f"/api/quizzes/{sid}").get_json()
        assert len(state["items"]) == 3  # the unanswered question is held back
        first = state["items"][0]["options"]
        assert first[3]["text"] == "All of the above"
        third = {o["text"]: o["label"] for o in state["items"][1]["options"]}
        ref = [t for t in third if t.startswith("Both")][0]
        expected = f"Both {third['3 nodes']} and {third['5 nodes']}"
        assert ref == expected
        seen_refs.add(ref)
    assert len(seen_refs) > 1


# ------------------------------------------------------------------ review / corrections
def test_review_fix_missing_answer_then_playable(client):
    uid, _ = upload_ready(client, [("m.pdf", pf.mixed_style())])
    q2 = client.get(f"/api/uploads/{uid}/review").get_json()["assignments"][0]["questions"][1]
    opts = [dict(o, is_correct=(i == 2)) for i, o in enumerate(q2["options"])]
    r = client.patch(f"/api/questions/{q2['id']}", json={"type": "single", "options": opts,
                                                          "explanation": "Because R.", "text": "Fixed text?"})
    body = r.get_json()
    assert r.status_code == 200 and body["playable"] and body["status"] == "verified"
    sid = start(client, uid)
    assert len(client.get(f"/api/quizzes/{sid}").get_json()["items"]) == 4


def test_review_validation_and_exclusion(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=2))])
    q = client.get(f"/api/uploads/{uid}/review").get_json()["assignments"][0]["questions"][0]
    opts = [dict(o, is_correct=True) for o in q["options"]]
    assert client.patch(f"/api/questions/{q['id']}", json={"options": opts}).status_code == 422
    assert client.patch(f"/api/questions/{q['id']}", json={"type": "bogus"}).status_code == 422
    client.patch(f"/api/questions/{q['id']}", json={"excluded": True})
    sid = start(client, uid)
    assert len(client.get(f"/api/quizzes/{sid}").get_json()["items"]) == 1


def test_change_type_to_numeric_and_reorder(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=3))])
    a = client.get(f"/api/uploads/{uid}/review").get_json()["assignments"][0]
    q = a["questions"][0]
    body = client.patch(f"/api/questions/{q['id']}", json={"type": "numeric", "options": [],
                                                            "numeric": {"value": "42"}}).get_json()
    assert body["type"] == "numeric" and body["numeric"]["min"] == 42 and body["playable"]
    ids = [x["id"] for x in a["questions"]][::-1]
    r = client.post(f"/api/assignments/{a['id']}/reorder", json={"question_ids": ids})
    assert [x["id"] for x in r.get_json()["questions"]] == ids
    assert client.post(f"/api/assignments/{a['id']}/reorder", json={"question_ids": ids[:1]}).status_code == 422


# ------------------------------------------------------------------ navigation, marking, results
def test_mark_clear_navigation_and_results(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=4))])
    sid = start(client, uid, mode="exam")
    state = client.get(f"/api/quizzes/{sid}").get_json()
    opts = [it["options"] for it in state["items"]]
    by_text = lambda i, t: [o["id"] for o in opts[i] if o["text"] == t]  # noqa: E731
    client.put(f"/api/quizzes/{sid}/items/0/answer", json={"option_ids": by_text(0, "Item A for 1")})  # right
    client.put(f"/api/quizzes/{sid}/items/1/answer", json={"option_ids": by_text(1, "Item A for 2")})  # wrong
    client.put(f"/api/quizzes/{sid}/items/2/answer", json={"option_ids": by_text(2, "Item C for 3")})  # right
    client.delete(f"/api/quizzes/{sid}/items/2/answer")  # cleared -> unanswered
    client.post(f"/api/quizzes/{sid}/items/3/state", json={"marked": True, "visited": True})
    s = client.get(f"/api/quizzes/{sid}").get_json()
    assert [i["answered"] for i in s["items"]] == [True, True, False, False]
    assert s["items"][3]["marked"] and s["items"][3]["visited"]
    res = client.post(f"/api/quizzes/{sid}/submit").get_json()["results"]
    assert (res["total"], res["attempted"], res["correct"], res["incorrect"], res["unanswered"]) == (4, 2, 1, 1, 2)
    assert res["accuracy"] == 50.0 and res["score"] == 25.0
    assert res["assignments"][0]["correct"] == 1
    # after submission nothing can change
    assert client.put(f"/api/quizzes/{sid}/items/3/answer", json={"option_ids": by_text(3, "Item D for 4")}).status_code == 409
    # retry incorrect only / unanswered only
    rid = client.post(f"/api/quizzes/{sid}/retry", json={"which": "incorrect"}).get_json()["id"]
    assert len(client.get(f"/api/quizzes/{rid}").get_json()["items"]) == 1
    rid = client.post(f"/api/quizzes/{sid}/retry", json={"which": "unanswered"}).get_json()["id"]
    assert len(client.get(f"/api/quizzes/{rid}").get_json()["items"]) == 2
    rid = client.post(f"/api/quizzes/{sid}/retry", json={"which": "marked"}).get_json()["id"]
    assert len(client.get(f"/api/quizzes/{rid}").get_json()["items"]) == 1
    hist = client.get("/api/history").get_json()["attempts"]
    assert len(hist) == 4 and any(h["accuracy"] == 50.0 for h in hist)


def test_timed_exam_auto_submits(client, app):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=2))])
    sid = start(client, uid, mode="exam", time_limit_minutes=1)
    s = client.get(f"/api/quizzes/{sid}").get_json()
    assert 50 < s["time_remaining"] <= 60
    with app.app_context():
        qs = db.session.get(QuizSession, sid)
        qs.created_at = qs.created_at - timedelta(minutes=2)
        db.session.commit()
    s = client.get(f"/api/quizzes/{sid}").get_json()
    assert s["status"] == "submitted"
    res = client.get(f"/api/quizzes/{sid}/results").get_json()["results"]
    assert res["auto_submitted"] and res["time_taken"] == 60
    assert client.post("/api/quizzes", json={"upload_id": uid, "mode": "exam",
                                             "time_limit_minutes": "abc"}).status_code == 422


def test_custom_subset_random_and_multi_assignment(client):
    uid, d = upload_ready(client, [("a.pdf", pf.nptel_style("X: Assignment 1", n=3)),
                                   ("b.pdf", pf.nptel_style("X: Assignment 2", n=4))])
    a1, a2 = [a["id"] for a in d["assignments"]]
    sid = start(client, uid, assignment_ids=[a2])
    assert len(client.get(f"/api/quizzes/{sid}").get_json()["items"]) == 4
    sid = start(client, uid, assignment_ids=[a1, a2])
    assert len(client.get(f"/api/quizzes/{sid}").get_json()["items"]) == 7
    sid = start(client, uid, assignment_ids=[a1, a2], random_count=5)
    assert len(client.get(f"/api/quizzes/{sid}").get_json()["items"]) == 5
    review = client.get(f"/api/uploads/{uid}/review").get_json()
    pick = [q["id"] for q in review["assignments"][1]["questions"][:2]]
    sid = start(client, uid, question_ids=pick)
    assert [i["question_id"] for i in client.get(f"/api/quizzes/{sid}").get_json()["items"]] == pick


def test_bookmarks(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=3))])
    sid = start(client, uid)
    qid = client.get(f"/api/quizzes/{sid}/items/1").get_json()["question_id"]
    client.put(f"/api/bookmarks/{qid}")
    assert client.get(f"/api/quizzes/{sid}/items/1").get_json()["bookmarked"] is True
    bid = start(client, uid, source="bookmarks")
    assert [i["question_id"] for i in client.get(f"/api/quizzes/{bid}").get_json()["items"]] == [qid]
    client.delete(f"/api/bookmarks/{qid}")
    assert client.post("/api/quizzes", json={"upload_id": uid, "source": "bookmarks"}).status_code == 422


# ------------------------------------------------------------------ access control
def test_other_visitors_cannot_see_or_touch_data(client, other_client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=2))])
    sid = start(client, uid)
    review = client.get(f"/api/uploads/{uid}/review").get_json()
    qid = review["assignments"][0]["questions"][0]["id"]
    asset = review["assignments"][0]["pages"][0]["url"]
    for url in (f"/api/uploads/{uid}", f"/api/uploads/{uid}/review", f"/api/quizzes/{sid}",
                f"/api/quizzes/{sid}/items/0", asset):
        assert other_client.get(url).status_code == 404, url
    assert other_client.patch(f"/api/questions/{qid}", json={"text": "hacked"}).status_code == 404
    assert other_client.delete(f"/api/uploads/{uid}").status_code == 404
    assert other_client.post("/api/quizzes", json={"upload_id": uid}).status_code == 404
    assert other_client.post(f"/api/quizzes/{sid}/submit").status_code == 404
    assert other_client.get("/api/uploads").get_json()["uploads"] == []
    assert other_client.get(f"/u/{uid}").status_code == 404
    assert client.get(asset).status_code == 200


def test_csrf_required_for_changes(client):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=1))])
    r = client.c.post("/api/quizzes", json={"upload_id": uid})  # no token header
    assert r.status_code == 403 and r.get_json()["error"]["code"] == "csrf_failed"
    r = client.c.post("/api/quizzes", json={"upload_id": uid}, headers={"X-CSRF-Token": "wrong"})
    assert r.status_code == 403


def test_delete_upload_removes_everything(client, app):
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=2))])
    sid = start(client, uid)
    assert client.delete(f"/api/uploads/{uid}").get_json()["deleted"]
    assert client.get(f"/api/uploads/{uid}").status_code == 404
    assert client.get(f"/api/quizzes/{sid}").status_code == 404
    with app.app_context():
        assert Question.query.count() == 0 and Option.query.count() == 0


def test_invalid_json_and_unknown_ids(client):
    r = client.c.post("/api/quizzes", data="not json", headers={"X-CSRF-Token": client.token},
                      content_type="application/json")
    assert r.status_code == 400 and r.get_json()["error"]["code"] == "invalid_json"
    assert client.get("/api/quizzes/doesnotexist").status_code == 404
    uid, _ = upload_ready(client, [("n.pdf", pf.nptel_style(n=1))])
    sid = start(client, uid)
    assert client.put(f"/api/quizzes/{sid}/items/0/answer", json={"option_ids": [999999]}).status_code == 400
    assert client.put(f"/api/quizzes/{sid}/items/0/answer", json={"option_ids": "1"}).status_code == 400


def test_rate_limit(app):
    from tests.conftest import ApiClient
    app.config["RATE_LIMIT_ENABLED"] = True
    app.config["RATE_LIMIT_UPLOAD"] = (2, 3600)
    c = ApiClient(app.test_client())
    codes = [c.upload([("x.exe", b"x")]).status_code for _ in range(3)]
    assert codes[-1] == 429


def test_pages_render_and_security_headers(client):
    for url in ("/", "/upload", "/library", "/privacy"):
        r = client.get(url)
        assert r.status_code == 200, url
        assert "Content-Security-Policy" in r.headers
    assert client.get("/healthz").get_json()["status"] == "ok"
    assert client.get("/nope").status_code == 404
