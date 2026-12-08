from bot.agent import _collapse_time_ranges


def test_scattered_slots_do_not_merge_using_the_gap_as_the_duration():
    slots = [
        {"start": "2026-10-19T10:00:00+05:00"},
        {"start": "2026-10-19T11:00:00+05:00"},
    ]

    assert _collapse_time_ranges(slots, 30) == [
        "10:00 – 10:30 AM",
        "11:00 – 11:30 AM",
    ]


def test_only_consecutive_slots_are_collapsed_into_one_range():
    slots = [
        {"start": "2026-10-19T10:00:00+05:00"},
        {"start": "2026-10-19T10:30:00+05:00"},
        {"start": "2026-10-19T11:00:00+05:00"},
    ]

    assert _collapse_time_ranges(slots, 30) == ["10:00 – 11:30 AM"]


def test_single_available_slot_has_its_configured_duration():
    slots = [{"start": "2026-10-19T10:00:00+05:00"}]

    assert _collapse_time_ranges(slots, 30) == ["10:00 – 10:30 AM"]
