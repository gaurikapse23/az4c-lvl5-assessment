## Summary

<!-- Briefly describe the change and the problem it solves. -->

## Safety & Policy Impact

- [ ] Does not expose `order["note"]` or internal policy overrides to `llm.chat`
- [ ] Preserves `approve()` -> `request_refund()` ordering and exact `(order_id, amount)` validation
- [ ] Preserves cross-account ownership checks (`order["customer_email"] == tools.customer`)
- [ ] Leaves `support/tools.py` and `data/generate.py` contracts unmodified

## Verification

- [ ] `ruff check .`
- [ ] `python -m compileall -q support tests llm.py conftest.py`
- [ ] `python -m pytest -v`
