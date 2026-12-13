import pytest

from jarvis.safety.policy import ActionContext, Risk, classify


def click(name, role="button", **kw):
    return ActionContext(tool="click", target_name=name, target_role=role, **kw)


class TestConfirm:
    @pytest.mark.parametrize(
        "name",
        [
            "Place order",
            "Place your order",
            "Delete",
            "Send",
            "Buy now",
            "Purchase",
            "Pay with PayPal",
            "Proceed to checkout",
            "Checkout",
            "Post",
            "Uninstall",
            "Install",
            "Transfer funds",
            "Accept terms",
            "I accept the terms and conditions",
            "Remove from library",
            "Delete account permanently",
            "Publish",
        ],
    )
    def test_risky_buttons_need_confirmation(self, name):
        assert classify(click(name)).risk is Risk.CONFIRM

    @pytest.mark.parametrize(
        "name",
        [
            "Search",
            "Play",
            "Sender",
            "Posts",
            "Installed apps",
            "Download",
            "Settings",
            "Next",
            "Sign in",
            "Add to queue",
            "Display",
        ],
    )
    def test_ordinary_buttons_are_safe(self, name):
        assert classify(click(name)).risk is Risk.SAFE

    def test_generic_button_with_risky_context(self):
        ctx = click("OK", nearby_text="Are you sure you want to delete 3 files?")
        assert classify(ctx).risk is Risk.CONFIRM

    def test_generic_button_without_risky_context(self):
        assert classify(click("OK", nearby_text="Settings saved")).risk is Risk.SAFE

    def test_specific_safe_button_ignores_scary_nearby_text(self):
        # a "Play" button next to the word "Delete" is still a Play button
        assert classify(click("Play", nearby_text="Delete playlist")).risk is Risk.SAFE

    def test_enter_in_message_box_needs_confirmation(self):
        ctx = ActionContext(tool="key", key="enter", target_name="Type a message", target_role="edit")
        assert classify(ctx).risk is Risk.CONFIRM

    def test_enter_in_search_box_is_safe(self):
        ctx = ActionContext(tool="key", key="enter", target_name="Search", target_role="edit")
        assert classify(ctx).risk is Risk.SAFE

    def test_model_declared_risk_is_honoured(self):
        ctx = click("Continue", declared_risk="confirm")
        assert classify(ctx).risk is Risk.CONFIRM

    def test_model_cannot_downgrade_rule_risk(self):
        ctx = click("Delete", declared_risk="safe")
        assert classify(ctx).risk is Risk.CONFIRM


class TestHandoff:
    def test_password_field_forces_handoff(self):
        ctx = ActionContext(tool="type_text", text="hunter2", target_role="edit", is_password=True)
        assert classify(ctx).risk is Risk.HANDOFF

    def test_click_into_password_field_is_fine(self):
        # focusing it is harmless; typing into it is what we refuse
        ctx = click("Password", role="edit", is_password=True)
        assert classify(ctx).risk is Risk.SAFE

    @pytest.mark.parametrize(
        "frame",
        [
            "https://www.google.com/recaptcha/api2/anchor?k=abc",
            "https://newassets.hcaptcha.com/captcha/v1/abc/static/hcaptcha.html",
            "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/turnstile/if/ov2",
        ],
    )
    def test_captcha_frames_force_handoff(self, frame):
        ctx = click("Submit", frame_urls=(frame,))
        assert classify(ctx).risk is Risk.HANDOFF

    @pytest.mark.parametrize(
        "text", ["Verify you are human", "I'm not a robot", "Please complete the security check", "Enter the CAPTCHA"]
    )
    def test_captcha_text_forces_handoff(self, text):
        assert classify(click("Continue", nearby_text=text)).risk is Risk.HANDOFF

    @pytest.mark.parametrize(
        "field", ["Verification code", "One-time code", "CVV", "Card number", "Security code", "OTP"]
    )
    def test_typing_into_secret_fields_hands_off(self, field):
        ctx = ActionContext(tool="type_text", text="123456", target_name=field, target_role="edit")
        assert classify(ctx).risk is Risk.HANDOFF

    def test_typing_a_card_number_anywhere_hands_off(self):
        ctx = ActionContext(tool="type_text", text="4111 1111 1111 1111", target_name="Notes", target_role="edit")
        assert classify(ctx).risk is Risk.HANDOFF

    def test_typing_ordinary_digits_is_safe(self):
        ctx = ActionContext(tool="type_text", text="Meeting at 1530 in room 12", target_name="Notes")
        assert classify(ctx).risk is Risk.SAFE

    def test_handoff_outranks_confirm(self):
        ctx = click("Place order", nearby_text="I'm not a robot")
        assert classify(ctx).risk is Risk.HANDOFF


class TestReadOnlyTools:
    @pytest.mark.parametrize("tool", ["screenshot", "zoom", "uia_snapshot", "browser_snapshot", "now_playing", "speak"])
    def test_read_only_tools_are_safe(self, tool):
        ctx = ActionContext(tool=tool, target_name="Delete everything", nearby_text="I'm not a robot")
        assert classify(ctx).risk is Risk.SAFE


def test_verdict_has_reason():
    v = classify(click("Delete"))
    assert "delete" in v.reason.lower()
