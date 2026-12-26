from handlers import _build_quality_buttons


def test_quality_callback_data_stays_within_telegram_limit():
    formats = [
        {"id": "extractor-format-code-" + ("x" * 100) + str(i), "label": f"{1080 - i * 60}p"}
        for i in range(12)
    ]
    keyboard = _build_quality_buttons(123456789, "0123456789ab", formats)
    callback_data = [button.callback_data for row in keyboard.inline_keyboard for button in row]

    assert callback_data
    assert all(len(value.encode("utf-8")) <= 64 for value in callback_data)
    assert callback_data[0] == "qty:123456789:0123456789ab:0"
