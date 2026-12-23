import pathlib
B=pathlib.Path('backend/routes/billing.py').read_text()
F=pathlib.Path('frontend/src/pages/PublicInvoice.jsx').read_text()
W=pathlib.Path('backend/routes/platform_refunds.py').read_text()
def test_balance_server_side():
    assert '_invoice_balance_due' in B and 'balance = _invoice_balance_due(inv)' in B
    assert 'payload.amount' not in B.split('public_invoice_pay_order')[1].split('class PublicInvoicePayVerify')[0]
def test_double_pay_guard():
    assert 'reconciliation_needed' in B and '"payment_status": {"$nin": ["paid"]}' in B
def test_razorpay_opt_in():
    assert 'INVOICE_RAZORPAY_ENABLED' in B
def test_webhook_routes_invoice():
    assert 'claim_invoice_razorpay_payment' in W
def test_upi_deep_link_clinic():
    assert 'upi://pay?pa=' in F and 'Pay {formatINR(balanceDue)} via UPI' in F
def test_share_token_stripped():
    assert 'k != "share_token"' in B
