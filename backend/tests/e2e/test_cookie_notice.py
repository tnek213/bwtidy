"""A fresh browser decides whether bwtidy can store anything before it logs in."""

import os

import pytest
from playwright.sync_api import BrowserContext, expect
from support.login import log_in, open_account
from support.pages import grid

from bwtidy.protocol import CONSENT_ACCEPTED, CONSENT_COOKIE


@pytest.mark.skipif(
    os.environ.get("BWTIDY_COOKIE_NOTICE", "1").strip() == "0",
    reason="the cookie notice is disabled",
)
def test_a_fresh_browser_can_decline_then_accept_and_log_in(fresh_context: BrowserContext):
    page = fresh_context.new_page()
    page.goto("/")
    expect(page.get_by_role("heading", name="Cookie notice")).to_be_visible()
    assert fresh_context.cookies() == []
    assert page.evaluate("localStorage.length") == 0
    expect(page.get_by_label("Email")).to_have_count(0)

    page.get_by_role("button", name="Decline").click()
    expect(page.get_by_role("status")).to_have_text("bwtidy cannot log you in without cookies.")
    assert fresh_context.cookies() == []
    assert page.evaluate("localStorage.length") == 0
    page.reload()
    expect(page.get_by_role("heading", name="Cookie notice")).to_be_visible()

    page.get_by_role("button", name="Accept").press("Enter")
    open_account_form = page.get_by_role("button", name="Continue", exact=True)
    expect(open_account_form).to_be_visible()
    [cookie] = fresh_context.cookies()
    assert cookie["name"] == CONSENT_COOKIE
    assert cookie["value"] == CONSENT_ACCEPTED
    assert cookie["sameSite"] == "Lax"
    assert page.evaluate("localStorage.length") == 0
    page.reload()
    expect(open_account_form).to_be_visible()

    open_account(page)
    log_in(page)
    grid(page)


@pytest.mark.skipif(
    os.environ.get("BWTIDY_COOKIE_NOTICE", "1").strip() != "0",
    reason="the cookie notice is enabled",
)
def test_a_fresh_browser_logs_in_without_a_notice_when_it_is_disabled(
    fresh_context: BrowserContext,
):
    page = fresh_context.new_page()
    page.goto("/")
    open_account(page)
    log_in(page)
    grid(page)
    assert CONSENT_COOKIE not in {cookie["name"] for cookie in fresh_context.cookies()}
