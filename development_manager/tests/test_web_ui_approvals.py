import json

from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect

URL = "http://jarvis.test/"
APPROVALS_API = "http://jarvis.test/api/approvals"

HTML = (
    Path(__file__).resolve().parents[2]
    / "jarvis/gateway/api/index.html"
).read_text(encoding="utf-8-sig")


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="msedge",
            headless=True,
        )
        yield browser
        browser.close()


@pytest.fixture
def approvals_page(browser):
    context = browser.new_context()
    context.route("**/*", lambda route: route.abort())

    page = context.new_page()

    page.add_init_script("window.setInterval = () => 0;")

    page.route_web_socket(
        "ws://jarvis.test/ws/events",
        lambda ws: None,
    )

    state = {
        "offline": False,
        "requests": [],
        "status": 200,
        "decision": None,
        "pending": [
            {
                "request_id": "APR-001",
                "reason": "Test confirmation",
                "step_id": "STEP-001",
            }
        ],
    }

    def handle_pending(route):
        if state["offline"]:
            route.abort()
        else:
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"pending": state["pending"]}),
            )

    def handle_decision(route):
        state["requests"].append(route.request.url)

        action = route.request.url.rsplit("/", 1)[-1]

        decision = state["decision"] or (
            "granted" if action == "grant" else "rejected"
        )

        if state["status"] == 200:
            state["pending"] = []

        route.fulfill(
            status=state["status"],
            content_type="application/json",
            body=json.dumps({
                "status": decision,
                "request_id": "APR-001",
            }),
        )

    page.route(
        URL,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=HTML,
        ),
    )

    page.route(APPROVALS_API, handle_pending)
    page.route(APPROVALS_API + "/**", handle_decision)

    page.goto(URL)

    expect(page.locator("#approvals-list")).to_contain_text(
        "Test confirmation"
    )

    yield page, state

    context.close()


def test_pending_approval_is_displayed(approvals_page):
    page, state = approvals_page

    expect(page.locator("#approvals-list")).to_contain_text(
        "APR-001"
    )

    expect(
        page.get_by_role("button", name="Одобрить")
    ).to_have_count(1)

    expect(
        page.get_by_role("button", name="Отклонить")
    ).to_have_count(1)


def test_approval_id_is_not_inline_javascript(approvals_page):
    page, state = approvals_page

    state["pending"][0]["request_id"] = 'id\'"><img src=x>'
    state["pending"][0]["reason"] = '<img src=x>'

    page.evaluate("loadApprovals()")

    expect(
        page.locator("#approvals-list [onclick]")
    ).to_have_count(0)

    expect(
        page.locator("#approvals-list img")
    ).to_have_count(0)

    expect(page.locator("#approvals-list")).to_contain_text(
        '<img src=x>'
    )


@pytest.mark.parametrize(
    "button,action,message",
    [
        ("Одобрить", "grant", "Операция одобрена"),
        ("Отклонить", "reject", "Операция отклонена"),
    ],
)
def test_confirmed_decision(
    approvals_page,
    button,
    action,
    message,
):
    page, state = approvals_page

    page.get_by_role("button", name=button).click()

    expect(page.locator("#toasts")).to_contain_text(message)

    expect(
        page.locator("#approvals-list button")
    ).to_have_count(0)

    assert len(state["requests"]) == 1
    assert state["requests"][0].endswith("/" + action)


def test_http_error_is_not_success(approvals_page):
    page, state = approvals_page

    state["status"] = 403

    page.get_by_role("button", name="Одобрить").click()

    expect(page.locator("#toasts")).to_contain_text(
        "Решение не подтверждено сервером"
    )

    expect(
        page.get_by_role("button", name="Одобрить")
    ).to_be_enabled()


def test_actual_decision_is_used(approvals_page):
    page, state = approvals_page

    state["decision"] = "rejected"

    page.get_by_role("button", name="Одобрить").click()

    expect(page.locator("#toasts")).to_contain_text(
        "Запрос отклонён сервером"
    )

    expect(page.locator("#toasts")).not_to_contain_text(
        "Операция одобрена"
    )


def test_duplicate_decision_is_blocked(approvals_page):
    page, state = approvals_page

    page.evaluate("""
        async () => {
            await Promise.all([
                resolveApproval('APR-001', 'grant'),
                resolveApproval('APR-001', 'reject')
            ]);
        }
    """)

    assert len(state["requests"]) == 1


def test_connection_loss_disables_approvals(approvals_page):
    page, state = approvals_page

    state["offline"] = True

    page.evaluate("loadApprovals()")

    expect(page.locator("#approvals-list")).to_contain_text(
        "Данные недоступны"
    )

    expect(
        page.locator("#approvals-list button")
    ).to_have_count(0)

    state["offline"] = False

    page.evaluate("loadApprovals()")

    expect(
        page.get_by_role("button", name="Одобрить")
    ).to_be_enabled()


def test_empty_pending_removes_old_buttons(approvals_page):
    page, state = approvals_page

    state["pending"] = []

    page.evaluate("loadApprovals()")

    expect(
        page.locator("#approvals-list button")
    ).to_have_count(0)
