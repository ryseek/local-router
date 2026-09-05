"""compute_rates: prefill/decode observability rules."""

from app.proxy.metrics import compute_rates


def test_nonstream_always_null():
    assert compute_rates(False, 250, 1000, 100, 50) == (None, None)


def test_missing_or_zero_ttft_null():
    assert compute_rates(True, None, 1000, 100, 50) == (None, None)
    assert compute_rates(True, 0, 1000, 100, 50) == (None, None)


def test_prefill_and_decode_exact():
    # 100 prompt tokens in 250 ms prefill -> 400 t/s; 60 subsequent tokens in 6 s decode -> 10 t/s
    prefill, decode = compute_rates(True, 250, 6250, 100, 61)
    assert prefill == 400.0
    assert decode == 10.0


def test_missing_counts_stay_null():
    prefill, decode = compute_rates(True, 250, 6250, None, None)
    assert prefill is None and decode is None
    prefill, decode = compute_rates(True, 250, 6250, 100, 0)
    assert prefill == 400.0 and decode is None


def test_decode_needs_positive_decode_window():
    # stream ended at the exact ttft instant -> no measurable decode
    assert compute_rates(True, 500, 500, 100, 10) == (200.0, None)
    assert compute_rates(True, 500, 400, 100, 10)[1] is None


def test_single_token_probe_is_not_decode_throughput():
    assert compute_rates(True, 970, 971, 3816, 1) == (3816 / 0.970, None)
    assert compute_rates(True, 970, 1970, 3816, 1)[1] is None


def test_first_token_is_excluded_from_decode_numerator():
    assert compute_rates(True, 500, 1500, 100, 2)[1] == 1.0
