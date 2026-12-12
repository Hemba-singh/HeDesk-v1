async def run_test(page, output_dir, page_url):

    import asyncio

    page.on("console", lambda msg: msg.type == "error" and print(f"CONSOLE ERR: {msg.text[:200]}"))
    await page.set_viewport_size({"width": 1600, "height": 1000})

    BASE = "https://clinic-dashboard-83.preview.emergentagent.com"

    async def login(email, password):
        await page.goto(f"{BASE}/login")
        await page.wait_for_load_state("networkidle")
        await page.fill('input[type="email"]', email)
        await page.fill('input[type="password"]', password)
        await page.click('button[type="submit"]', force=True)
        await page.wait_for_url("**/dashboard**", timeout=10000)

    # Login as doctor
    try:
        await login("doctor@demo.com", "demo123")
        print("PASS: login doctor")
    except Exception as e:
        print(f"FAIL login doctor: {e}")

    await page.goto(f"{BASE}/queue")
    await page.wait_for_selector('[data-testid="queue-page"]', timeout=10000)
    await page.wait_for_timeout(1500)

    # Switch to Reception view
    await page.click('[data-testid="queue-view-reception"]', force=True)
    await page.wait_for_selector('[data-testid="reception-queue-view"]', timeout=5000)
    print("PASS: switched to reception view")

    # Search for a patient
    await page.fill('[data-testid="reception-patient-search"]', "TEST")
    await page.wait_for_timeout(1200)
    results = await page.query_selector_all('[data-testid^="reception-checkin-"]')
    print(f"Search results count: {len(results)}")

    patient_name = None
    if len(results) == 0:
        # Try "a"? Need at least 2 chars. Try common letter combos.
        await page.fill('[data-testid="reception-patient-search"]', "")
        await page.fill('[data-testid="reception-patient-search"]', "pa")
        await page.wait_for_timeout(1200)
        results = await page.query_selector_all('[data-testid^="reception-checkin-"]')
        print(f"Search 'pa' results count: {len(results)}")

    if len(results) == 0:
        # Fetch patients via API: navigate to /patients
        await page.goto(f"{BASE}/patients")
        await page.wait_for_load_state("networkidle")
        await page.wait_for_timeout(1500)
        # Grab first patient name from the page
        names = await page.evaluate("""() => {
            const rows = document.querySelectorAll('[class*="patient"], tr, [data-testid*="patient"]');
            const texts = [];
            document.querySelectorAll('td, span, div').forEach(el => {
                const t = el.textContent?.trim();
                if (t && t.length > 2 && t.length < 50 && /^[A-Za-z][A-Za-z ._-]*$/.test(t)) texts.push(t);
            });
            return texts.slice(0, 30);
        }""")
        print(f"Patient page texts sample: {names[:15]}")
        await page.goto(f"{BASE}/queue")
        await page.wait_for_selector('[data-testid="reception-queue-view"]', timeout=5000)
        await page.wait_for_timeout(1000)

    # Try searching again with better term
    if len(results) == 0:
        await page.fill('[data-testid="reception-patient-search"]', "ra")
        await page.wait_for_timeout(1200)
        results = await page.query_selector_all('[data-testid^="reception-checkin-"]')
        print(f"Search 'ra' results: {len(results)}")

    if len(results) == 0:
        await page.fill('[data-testid="reception-patient-search"]', "sh")
        await page.wait_for_timeout(1200)
        results = await page.query_selector_all('[data-testid^="reception-checkin-"]')
        print(f"Search 'sh' results: {len(results)}")

    if len(results) > 0:
        # Get patient name
        pname = await results[0].inner_text()
        print(f"Clicking patient: {pname[:60]}")
        await results[0].click(force=True)
        await page.wait_for_timeout(2500)
        # Check waiting list now has a patient
        waiting_rows = await page.query_selector_all('[data-testid^="reception-waiting-row-"]')
        print(f"PASS checkin: waiting rows now = {len(waiting_rows)}")
        if len(waiting_rows) > 0:
            # extract appointment_id from first row
            ap_id = await waiting_rows[0].get_attribute("data-testid")
            ap_id = ap_id.replace("reception-waiting-row-", "")
            print(f"New appointment_id: {ap_id}")
    else:
        print("FAIL: Could not find any patients to check in")

    # Switch to Doctor view
    await page.click('[data-testid="queue-view-doctor"]', force=True)
    await page.wait_for_timeout(1500)
    # Check if call next button is enabled
    call_next_btn = await page.query_selector('[data-testid="doctor-call-next-btn"]')
    if call_next_btn:
        disabled = await call_next_btn.is_disabled()
        print(f"doctor-call-next-btn disabled: {disabled}")
        if not disabled:
            await call_next_btn.click(force=True)
            await page.wait_for_timeout(2000)
            # Check status after call
            card_text = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"After CALL NEXT card text contains 'Called': {'Called' in card_text}")

            # Click Start
            start_btn = await page.query_selector('[data-testid="doctor-start-btn"]')
            if start_btn:
                await start_btn.click(force=True)
                await page.wait_for_timeout(2000)
                card_text = await page.inner_text('[data-testid="doctor-current-card"]')
                print(f"After START card text contains 'In consultation': {'In consultation' in card_text}")
            else:
                print("FAIL: no doctor-start-btn visible")

            # Reload test persistence
            await page.reload()
            await page.wait_for_selector('[data-testid="queue-page"]', timeout=10000)
            await page.wait_for_timeout(2000)
            # Switch to doctor view again if needed
            await page.click('[data-testid="queue-view-doctor"]', force=True)
            await page.wait_for_timeout(1500)
            card_text = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"REFRESH PERSISTENCE: after reload still 'In consultation': {'In consultation' in card_text}")

            # Complete
            complete_btn = await page.query_selector('[data-testid="doctor-complete-btn"]')
            if complete_btn:
                await complete_btn.click(force=True)
                await page.wait_for_timeout(2000)
                card_text = await page.inner_text('[data-testid="doctor-current-card"]')
                print(f"After COMPLETE card shows 'No active patient': {'No active patient' in card_text}")
            else:
                print("FAIL: no doctor-complete-btn")
        else:
            print("Call next disabled - no patients waiting")
    else:
        print("FAIL: doctor-call-next-btn not found")

    await page.screenshot(path="/app/test_reports/screenshots/automation_output/20261107_100411_f841fa6e6a9c/after_complete.jpeg", type="jpeg", quality=40, full_page=False)

    # Switch to reception, check billing pending
    await page.click('[data-testid="queue-view-reception"]', force=True)
    await page.wait_for_timeout(1500)
    billing_rows = await page.query_selector_all('[data-testid^="billing-pending-row-"]')
    print(f"BILLING SEPARATION: billing pending rows = {len(billing_rows)}")

    appt_id_for_billing = None
    if len(billing_rows) > 0:
        bid = await billing_rows[0].get_attribute("data-testid")
        appt_id_for_billing = bid.replace("billing-pending-row-", "")
        row_text = await billing_rows[0].inner_text()
        print(f"Billing row text: {row_text[:200]}")
        print(f"'No bill' badge present: {'No bill' in row_text}")

    # PARTIAL PAYMENT
    if appt_id_for_billing:
        collect_btn = await page.query_selector(f'[data-testid="collect-payment-{appt_id_for_billing}"]')
        if collect_btn:
            await collect_btn.click(force=True)
            await page.wait_for_selector('[data-testid="collect-payment-dialog"]', timeout=5000)
            await page.wait_for_timeout(500)
            # Get default amount
            default_amt = await page.input_value('[data-testid="collect-amount-input"]')
            print(f"Default amount: {default_amt}")
            # Set amount to 200
            await page.fill('[data-testid="collect-amount-input"]', "200")
            # Pick UPI
            await page.click('[data-testid="collect-method-upi"]', force=True)
            await page.wait_for_timeout(300)
            # Type UTR
            await page.fill('[data-testid="collect-reference-input"]', "UTR_TEST_123456")
            # Submit
            await page.click('[data-testid="collect-submit-btn"]', force=True)
            await page.wait_for_timeout(2500)
            # Still in billing pending?
            billing_rows = await page.query_selector_all('[data-testid^="billing-pending-row-"]')
            print(f"After partial pay - billing rows: {len(billing_rows)}")
            row = await page.query_selector(f'[data-testid="billing-pending-row-{appt_id_for_billing}"]')
            if row:
                row_text = await row.inner_text()
                print(f"PARTIAL row text: {row_text[:250]}")
                print(f"Has 'Partial' badge: {'Partial' in row_text or 'partial' in row_text.lower()}")

            # Collect remaining balance
            collect_btn2 = await page.query_selector(f'[data-testid="collect-payment-{appt_id_for_billing}"]')
            if collect_btn2:
                await collect_btn2.click(force=True)
                await page.wait_for_selector('[data-testid="collect-payment-dialog"]', timeout=5000)
                await page.wait_for_timeout(500)
                remaining = await page.input_value('[data-testid="collect-amount-input"]')
                print(f"Remaining balance in dialog: {remaining}")
                await page.click('[data-testid="collect-submit-btn"]', force=True)
                await page.wait_for_timeout(2500)
                row_after = await page.query_selector(f'[data-testid="billing-pending-row-{appt_id_for_billing}"]')
                print(f"After full pay - billing row removed: {row_after is None}")
        else:
            print(f"FAIL: no collect-payment-{appt_id_for_billing} btn")

    print("=== HAPPY PATH + PARTIAL PAYMENT DONE ===")

