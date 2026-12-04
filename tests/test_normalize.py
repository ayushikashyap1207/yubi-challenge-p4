from src.normalize import mask_digits, normalize_text


def test_spoken_digits() -> None:
    assert normalize_text("four five six").text == "456"
    assert normalize_text("double five").text == "55"
    assert normalize_text("triple nine").text == "999"


def test_number_words() -> None:
    assert normalize_text("five thousand").text == "5000"
    assert normalize_text("twelve thousand four hundred fifty").text == "12450"
    assert normalize_text("one hundred and five").text == "105"


def test_hinglish_and_contractions() -> None:
    assert normalize_text("Phone mat karo").text == "do not call"
    assert normalize_text("Don't call me").text == "do not call me"
    assert normalize_text("Stop calling me").text == "stop calling me"


def test_asr_fixes() -> None:
    assert normalize_text("my balence is due").text == "my balance is due"
    assert normalize_text("acct number").text == "account number"


def test_span_mapping_points_to_original_text() -> None:
    normalized = normalize_text("Your account number is four five six seven.")
    matches = normalized.find_regex(r"account\s*(?:number|no|#)?\s*(?:is|:)?\s*\d{4,}")
    assert matches
    assert "four five six seven" in matches[0].text
    assert matches[0].orig_start == 5


def test_phrase_evidence() -> None:
    normalized = normalize_text("I said stop calling me, please.")
    matches = normalized.find_phrase("stop calling")
    assert matches
    assert matches[0].text == "stop calling"


def test_mask_digits_keeps_only_last_two() -> None:
    assert mask_digits("balance 12450 account 456789") == "balance ***50 account ****89"
    assert mask_digits("short 12") == "short 12"
