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
        await page.wait_for_timeout(800)

    # ============ SKIP + RECALL ============
    await login("doctor@demo.com", "demo123")
    await page.goto(f"{BASE}/queue")
    await page.wait_for_selector('[data-testid="queue-page"]', timeout=10000)
    await page.wait_for_timeout(2000)

    # We are doctor - default view is doctor. We need an existing waiting patient.
    # Check if there are existing waiting rows (from prior test runs)
    waiting_rows = await page.query_selector_all('[data-testid^="doctor-waiting-row-"]')
    print(f"Existing doctor-waiting rows on load: {len(waiting_rows)}")

    appt_id = None
    if waiting_rows:
        tid = await waiting_rows[0].get_attribute("data-testid")
        appt_id = tid.replace("doctor-waiting-row-", "")
    else:
        # Check in via reception
        await page.click('[data-testid="queue-view-reception"]', force=True)
        await page.wait_for_selector('[data-testid="reception-queue-view"]', timeout=5000)
        await page.wait_for_timeout(1000)
        await page.fill('[data-testid="reception-patient-search"]', "TEST")
        await page.wait_for_timeout(1200)
        btns = await page.query_selector_all('[data-testid="reception-search-results"] button')
        if btns:
            await btns[0].click(force=True)
            await page.wait_for_timeout(2500)
        await page.click('[data-testid="queue-view-doctor"]', force=True)
        await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=5000)
        await page.wait_for_timeout(2500)
        waiting_rows = await page.query_selector_all('[data-testid^="doctor-waiting-row-"]')
        print(f"After check-in doctor-waiting rows: {len(waiting_rows)}")
        if waiting_rows:
            tid = await waiting_rows[0].get_attribute("data-testid")
            appt_id = tid.replace("doctor-waiting-row-", "")

    print(f"Using appt_id for skip/recall: {appt_id}")

    if appt_id:
        # Click skip icon in waiting row
        skip_btn = await page.query_selector(f'[data-testid="doctor-skip-{appt_id}"]')
        print(f"doctor-skip-{appt_id} found: {skip_btn is not None}")
        if skip_btn:
            await skip_btn.click(force=True)
            await page.wait_for_timeout(2500)
            skipped_row = await page.query_selector(f'[data-testid="doctor-skipped-row-{appt_id}"]')
            print(f"SKIP → moved to skipped list: {skipped_row is not None}")
            # Recall
            recall_btn = await page.query_selector(f'[data-testid="doctor-recall-{appt_id}"]')
            if recall_btn:
                await recall_btn.click(force=True)
                await page.wait_for_timeout(2500)
                card_text = await page.inner_text('[data-testid="doctor-current-card"]')
                print(f"RECALL → 'Called' in current card: {'Called' in card_text}")
                # cleanup: skip again to leave queue clean
                skip_btn2 = await page.query_selector('[data-testid="doctor-skip-btn"]')
                if skip_btn2:
                    await skip_btn2.click(force=True)
                    await page.wait_for_timeout(1500)

    # Also quickly test CALL NEXT button since previous iteration couldn't
    # Add another check-in
    await page.click('[data-testid="queue-view-reception"]', force=True)
    await page.wait_for_selector('[data-testid="reception-queue-view"]', timeout=5000)
    await page.wait_for_timeout(1000)
    await page.fill('[data-testid="reception-patient-search"]', "TEST")
    await page.wait_for_timeout(1200)
    btns = await page.query_selector_all('[data-testid="reception-search-results"] button')
    if btns:
        await btns[0].click(force=True)
        await page.wait_for_timeout(2500)

    await page.click('[data-testid="queue-view-doctor"]', force=True)
    await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=5000)
    await page.wait_for_timeout(2500)
    # Search for any call button
    call_btn = await page.query_selector('[data-testid="doctor-call-next-btn"]')
    call_inline = await page.query_selector('[data-testid="doctor-call-next-inline-btn"]')
    print(f"doctor-call-next-btn: {call_btn is not None}, inline: {call_inline is not None}")
    target = call_btn or call_inline
    if target:
        disabled = await target.is_disabled()
        print(f"call-next disabled: {disabled}")
        if not disabled:
            await target.click(force=True)
            await page.wait_for_timeout(2500)
            card_text = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"CALL NEXT → 'Called' present: {'Called' in card_text}")

    print("=== DOCTOR FLOW TESTS DONE ===")

    # ============ ROLE RULES (receptionist) ============
    # Logout
    await page.goto(f"{BASE}/login")  # should force logout via re-login
    await page.wait_for_load_state("networkidle")
    # check if we still logged in - if so, hit logout
    if "/dashboard" in page.url or "/queue" in page.url:
        # logout via API
        await page.evaluate("fetch('/api/auth/logout', {method:'POST', credentials:'include'})")
        await page.wait_for_timeout(1000)
        await page.goto(f"{BASE}/login")

    await login("receptionist@demo.com", "demo123")
    await page.goto(f"{BASE}/queue")
    await page.wait_for_selector('[data-testid="queue-page"]', timeout=10000)
    await page.wait_for_timeout(2000)

    # Default should be reception view
    rv = await page.query_selector('[data-testid="reception-queue-view"]')
    print(f"Receptionist default = reception view: {rv is not None}")

    # Check buttons visible on reception: collect, priority, up/down
    waiting_rows = await page.query_selector_all('[data-testid^="reception-waiting-row-"]')
    print(f"Reception waiting rows: {len(waiting_rows)}")
    if waiting_rows:
        tid = await waiting_rows[0].get_attribute("data-testid")
        ap = tid.replace("reception-waiting-row-", "")
        pri = await page.query_selector(f'[data-testid="reception-priority-{ap}"]')
        up = await page.query_selector(f'[data-testid="reception-up-{ap}"]')
        down = await page.query_selector(f'[data-testid="reception-down-{ap}"]')
        print(f"Receptionist sees priority/up/down: pri={pri is not None}, up={up is not None}, down={down is not None}")

    # Switch to doctor view and try to call next → should 403
    await page.click('[data-testid="queue-view-doctor"]', force=True)
    await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=5000)
    await page.wait_for_timeout(2500)

    # Grab a waiting row's call button or main call-next
    call_btn = await page.query_selector('[data-testid="doctor-call-next-btn"]')
    if call_btn and not await call_btn.is_disabled():
        await call_btn.click(force=True)
        await page.wait_for_timeout(2500)
        # Check if error toast appeared or UI handled
        # Also check still on queue page (no crash)
        on_queue = await page.is_visible('[data-testid="queue-page"]')
        print(f"After receptionist call-next: still on queue page (no crash) = {on_queue}")
        card_text = await page.inner_text('[data-testid="doctor-current-card"]')
        print(f"Current card still 'No active patient' (403 prevented): {'No active patient' in card_text}")

    # Try doctor-call on waiting row
    waiting_rows_doc = await page.query_selector_all('[data-testid^="doctor-waiting-row-"]')
    if waiting_rows_doc:
        tid = await waiting_rows_doc[0].get_attribute("data-testid")
        ap = tid.replace("doctor-waiting-row-", "")
        doc_call = await page.query_selector(f'[data-testid="doctor-call-{ap}"]')
        if doc_call:
            await doc_call.click(force=True)
            await page.wait_for_timeout(2000)
            card_text = await page.inner_text('[data-testid="doctor-current-card"]')
            # Should have failed - no active patient
            print(f"Receptionist clicks doctor-call: no active patient still = {'No active patient' in card_text}")

    print("=== ROLE RULES DONE ===")

    # ============ REGRESSION ============
    # /billing
    await page.goto(f"{BASE}/billing")
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(1500)
    # Check nothing crashed - look for common billing page content
    title_ok = await page.evaluate("() => !!document.querySelector('h1, h2, [data-testid*=billing]')")
    print(f"/billing loads (receptionist - may be 403): title/billing element = {title_ok}, url = {page.url}")

    # Some report says receptionist cannot see /billing. Switch user for safer regression.
    await page.evaluate("fetch('/api/auth/logout', {method:'POST', credentials:'include'})")
    await page.wait_for_timeout(800)

    await login("doctor@demo.com", "demo123")
    await page.goto(f"{BASE}/billing")
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(1500)
    title_ok = await page.evaluate("() => !!document.querySelector('h1, h2')")
    print(f"/billing loads (doctor): {title_ok}, url={page.url}")

    await page.goto(f"{BASE}/billing/new")
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(1500)
    title_ok = await page.evaluate("() => !!document.querySelector('h1, h2, form')")
    print(f"/billing/new loads (doctor): {title_ok}, url={page.url}")

    await page.goto(f"{BASE}/appointments")
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(1500)
    print(f"/appointments loads: {await page.is_visible('h1, h2')}, url={page.url}")

    await page.goto(f"{BASE}/dashboard")
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(1500)
    print(f"/dashboard loads: {await page.is_visible('h1, h2')}, url={page.url}")

    # Sidebar profile menu
    pt = await page.query_selector('[data-testid="profile-toggle"]')
    print(f"profile-toggle visible: {pt is not None}")
    if pt:
        await pt.click(force=True)
        await page.wait_for_timeout(600)
        menu = await page.is_visible('[data-testid="profile-menu"]')
        nav_team = await page.is_visible('[data-testid="nav-team"]')
        nav_sub = await page.is_visible('[data-testid="nav-subscription"]')
        nav_set = await page.is_visible('[data-testid="nav-settings"]')
        logout = await page.is_visible('[data-testid="logout-btn"]')
        print(f"profile-menu={menu}, team={nav_team}, sub={nav_sub}, settings={nav_set}, logout={logout}")

    print("=== ALL DONE ===")

