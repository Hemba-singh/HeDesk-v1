async def run_test(page, output_dir, page_url):

    import asyncio
    page.on("console", lambda msg: msg.type == "error" and print(f"ERR: {msg.text[:150]}"))
    await page.set_viewport_size({"width": 1600, "height": 1000})
    BASE = "https://clinic-dashboard-83.preview.emergentagent.com"

    async def login(email, password):
        await page.goto(f"{BASE}/login")
        await page.wait_for_load_state("networkidle")
        await page.fill('input[type="email"]', email)
        await page.fill('input[type="password"]', password)
        await page.click('button[type="submit"]', force=True)
        await page.wait_for_url("**/dashboard**", timeout=10000)

    await login("doctor@demo.com", "demo123")
    await page.goto(f"{BASE}/queue")
    await page.wait_for_selector('[data-testid="queue-page"]', timeout=10000)
    await page.click('[data-testid="queue-view-reception"]', force=True)
    await page.wait_for_timeout(1500)

    # Search with scoped selector
    await page.fill('[data-testid="reception-patient-search"]', "TEST")
    await page.wait_for_timeout(1200)
    # Pick patient result inside reception-search-results container
    patient_btns = await page.query_selector_all('[data-testid="reception-search-results"] button')
    print(f"Patient search dropdown buttons: {len(patient_btns)}")
    if len(patient_btns) > 0:
        pname_text = await patient_btns[0].inner_text()
        print(f"Clicking: {pname_text[:80].replace(chr(10),' | ')}")
        await patient_btns[0].click(force=True)
        await page.wait_for_timeout(2500)
        waiting_rows = await page.query_selector_all('[data-testid^="reception-waiting-row-"]')
        print(f"Waiting rows after check-in: {len(waiting_rows)}")
        ap_id_1 = None
        if len(waiting_rows) > 0:
            tid = await waiting_rows[0].get_attribute("data-testid")
            ap_id_1 = tid.replace("reception-waiting-row-", "")
            print(f"appt1 = {ap_id_1}")
            # Check token badge present
            row_text = await waiting_rows[0].inner_text()
            print(f"Row text: {row_text[:150]}")

    # Switch to doctor view - test CALL NEXT
    await page.click('[data-testid="queue-view-doctor"]', force=True)
    await page.wait_for_timeout(1500)

    call_btn = await page.query_selector('[data-testid="doctor-call-next-btn"]')
    if call_btn and not await call_btn.is_disabled():
        await call_btn.click(force=True)
        await page.wait_for_timeout(2000)
        card_text = await page.inner_text('[data-testid="doctor-current-card"]')
        print(f"CALL NEXT: 'Called' in card = {'Called' in card_text}")

        # START
        start_btn = await page.query_selector('[data-testid="doctor-start-btn"]')
        if start_btn:
            await start_btn.click(force=True)
            await page.wait_for_timeout(2000)
            card_text = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"START: 'In consultation' in card = {'In consultation' in card_text}")

        # REFRESH PERSISTENCE
        await page.reload()
        await page.wait_for_selector('[data-testid="queue-page"]', timeout=10000)
        await page.wait_for_timeout(2000)
        # Should already be doctor view since doctor user default
        card_text = await page.inner_text('[data-testid="doctor-current-card"]')
        print(f"REFRESH PERSISTENCE: 'In consultation' still showing = {'In consultation' in card_text}")

        # COMPLETE
        complete_btn = await page.query_selector('[data-testid="doctor-complete-btn"]')
        if complete_btn:
            await complete_btn.click(force=True)
            await page.wait_for_timeout(2500)
            card_text = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"COMPLETE: 'No active patient' = {'No active patient' in card_text}")
    else:
        print(f"Call-next disabled or missing: {call_btn}")

    # ====== SKIP + RECALL ======
    print("=== SKIP + RECALL test ===")
    await page.click('[data-testid="queue-view-reception"]', force=True)
    await page.wait_for_timeout(1500)
    await page.fill('[data-testid="reception-patient-search"]', "TEST")
    await page.wait_for_timeout(1200)
    patient_btns = await page.query_selector_all('[data-testid="reception-search-results"] button')
    if len(patient_btns) > 0:
        await patient_btns[0].click(force=True)
        await page.wait_for_timeout(2500)
        waiting_rows = await page.query_selector_all('[data-testid^="reception-waiting-row-"]')
        if waiting_rows:
            tid = await waiting_rows[0].get_attribute("data-testid")
            ap_id_2 = tid.replace("reception-waiting-row-", "")
            print(f"Checked in appt2 = {ap_id_2}")
            # Switch to doctor view
            await page.click('[data-testid="queue-view-doctor"]', force=True)
            await page.wait_for_timeout(1500)
            skip_btn = await page.query_selector(f'[data-testid="doctor-skip-{ap_id_2}"]')
            print(f"doctor-skip-{ap_id_2} exists: {skip_btn is not None}")
            if skip_btn:
                await skip_btn.click(force=True)
                await page.wait_for_timeout(2000)
                # Check skipped list
                skipped_row = await page.query_selector(f'[data-testid="doctor-skipped-row-{ap_id_2}"]')
                print(f"SKIP: moved to Skipped card = {skipped_row is not None}")
                # Recall
                recall_btn = await page.query_selector(f'[data-testid="doctor-recall-{ap_id_2}"]')
                if recall_btn:
                    await recall_btn.click(force=True)
                    await page.wait_for_timeout(2000)
                    card_text = await page.inner_text('[data-testid="doctor-current-card"]')
                    print(f"RECALL: 'Called' in current card = {'Called' in card_text}")
                else:
                    print("FAIL: no recall button")

