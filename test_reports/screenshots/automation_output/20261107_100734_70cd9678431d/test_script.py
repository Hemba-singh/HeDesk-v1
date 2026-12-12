async def run_test(page, output_dir, page_url):

    import asyncio
    err_log = []
    toast_log = []
    page.on("console", lambda msg: msg.type == "error" and err_log.append(msg.text[:150]))
    await page.set_viewport_size({"width": 1600, "height": 1000})
    BASE = "https://clinic-dashboard-83.preview.emergentagent.com"

    async def login(email, password):
        # ensure logged out
        try:
            await page.evaluate("fetch('/api/auth/logout', {method:'POST', credentials:'include'})")
        except: pass
        await page.goto(f"{BASE}/login")
        await page.wait_for_load_state("networkidle")
        await page.wait_for_timeout(500)
        await page.fill('input[type="email"]', email)
        await page.fill('input[type="password"]', password)
        await page.click('button[type="submit"]', force=True)
        await page.wait_for_url("**/dashboard**", timeout=10000)
        await page.wait_for_timeout(800)

    # =========== CALL NEXT verification ===========
    await login("doctor@demo.com", "demo123")
    await page.goto(f"{BASE}/queue")
    await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=10000)
    await page.wait_for_timeout(2500)

    # Requeue skipped patient first
    req_btns = await page.query_selector_all('[data-testid^="doctor-recall-"]')
    if req_btns:
        print("Recalling skipped patient to get a waiting patient...")
        await req_btns[0].click(force=True)
        await page.wait_for_timeout(2000)
        # Now there's a called patient - skip them to put back to waiting via requeue path
        # Just use whatever state we have
    # Count waiting
    wait_rows = await page.query_selector_all('[data-testid^="doctor-waiting-row-"]')
    print(f"Waiting rows: {len(wait_rows)}")

    # If there's a called/in-consult now, try complete or skip them first
    card_text = await page.inner_text('[data-testid="doctor-current-card"]')
    print(f"Current card state: {card_text[:120].replace(chr(10),' | ')}")

    call_btn = await page.query_selector('[data-testid="doctor-call-next-btn"]')
    if call_btn:
        disabled = await call_btn.is_disabled()
        print(f"doctor-call-next-btn disabled: {disabled}, wait_count={len(wait_rows)}")
        if not disabled:
            await call_btn.click(force=True)
            await page.wait_for_timeout(2500)
            card_text = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"CALL NEXT result: 'Called' in card = {'Called' in card_text}")
            # START
            start_btn = await page.query_selector('[data-testid="doctor-start-btn"]')
            if start_btn:
                await start_btn.click(force=True)
                await page.wait_for_timeout(2500)
                card_text = await page.inner_text('[data-testid="doctor-current-card"]')
                print(f"START result: 'In consultation' = {'In consultation' in card_text}")
                # REFRESH PERSISTENCE
                await page.reload()
                await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=10000)
                await page.wait_for_timeout(2500)
                card_text = await page.inner_text('[data-testid="doctor-current-card"]')
                print(f"REFRESH PERSISTENCE: 'In consultation' persists = {'In consultation' in card_text}")
                # COMPLETE
                comp_btn = await page.query_selector('[data-testid="doctor-complete-btn"]')
                if comp_btn:
                    await comp_btn.click(force=True)
                    await page.wait_for_timeout(2500)
                    card_text = await page.inner_text('[data-testid="doctor-current-card"]')
                    print(f"COMPLETE result: 'No active patient' = {'No active patient' in card_text}")
    else:
        inline = await page.query_selector('[data-testid="doctor-call-next-inline-btn"]')
        print(f"Only inline call-next: {inline is not None}")

    # ============ ROLE RULES ============
    print("\n=== ROLE RULES ===")
    await login("receptionist@demo.com", "demo123")
    await page.goto(f"{BASE}/queue")
    await page.wait_for_selector('[data-testid="queue-page"]', timeout=10000)
    await page.wait_for_timeout(2500)

    # Default view is reception
    rv = await page.query_selector('[data-testid="reception-queue-view"]')
    print(f"Receptionist default = reception view: {rv is not None}")

    # Check buttons
    waiting_rows = await page.query_selector_all('[data-testid^="reception-waiting-row-"]')
    print(f"Reception waiting: {len(waiting_rows)}")
    if waiting_rows:
        tid = await waiting_rows[0].get_attribute("data-testid")
        ap = tid.replace("reception-waiting-row-", "")
        print(f"  priority btn: {await page.query_selector(f'[data-testid=\"reception-priority-{ap}\"]') is not None}")
        print(f"  up btn: {await page.query_selector(f'[data-testid=\"reception-up-{ap}\"]') is not None}")
        print(f"  down btn: {await page.query_selector(f'[data-testid=\"reception-down-{ap}\"]') is not None}")

    # Switch to doctor view
    await page.click('[data-testid="queue-view-doctor"]', force=True)
    await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=5000)
    await page.wait_for_timeout(2500)

    # Try call-next → expect 403
    responses = []
    def on_response(r):
        if "/api/queue/" in r.url and r.request.method in ("POST", "PATCH"):
            responses.append((r.request.method, r.url.split("/api/queue/")[1][:60], r.status))
    page.on("response", on_response)

    call_btn = await page.query_selector('[data-testid="doctor-call-next-btn"]')
    if call_btn and not await call_btn.is_disabled():
        await call_btn.click(force=True)
        await page.wait_for_timeout(2500)
        print(f"Receptionist call-next responses: {responses}")
        is_403 = any(status == 403 for _, _, status in responses)
        print(f"Receptionist call-next → got 403: {is_403}")
        on_queue = await page.is_visible('[data-testid="queue-page"]')
        print(f"UI still usable (no crash): {on_queue}")

    # Also try doctor-call on a specific row
    wr = await page.query_selector_all('[data-testid^="doctor-waiting-row-"]')
    if wr:
        tid = await wr[0].get_attribute("data-testid")
        ap = tid.replace("doctor-waiting-row-", "")
        responses.clear()
        dc = await page.query_selector(f'[data-testid="doctor-call-{ap}"]')
        if dc:
            await dc.click(force=True)
            await page.wait_for_timeout(2000)
            print(f"Receptionist doctor-call-{ap} responses: {responses}")

    # ============ REGRESSION ============
    print("\n=== REGRESSION ===")
    # Use doctor for billing access
    await login("doctor@demo.com", "demo123")

    for path in ["/billing", "/billing/new", "/appointments", "/dashboard"]:
        await page.goto(f"{BASE}{path}")
        await page.wait_for_load_state("networkidle")
        await page.wait_for_timeout(1500)
        has_content = await page.evaluate("() => document.body.innerText.length > 200")
        print(f"{path} → loads, url={page.url.replace(BASE,'')}, hasContent={has_content}")

    # Sidebar profile menu
    pt = await page.query_selector('[data-testid="profile-toggle"]')
    print(f"profile-toggle: {pt is not None}")
    if pt:
        await pt.click(force=True)
        await page.wait_for_timeout(600)
        print(f"  profile-menu: {await page.is_visible('[data-testid=\"profile-menu\"]')}")
        print(f"  nav-team: {await page.is_visible('[data-testid=\"nav-team\"]')}")
        print(f"  nav-subscription: {await page.is_visible('[data-testid=\"nav-subscription\"]')}")
        print(f"  nav-settings: {await page.is_visible('[data-testid=\"nav-settings\"]')}")
        print(f"  logout-btn: {await page.is_visible('[data-testid=\"logout-btn\"]')}")

    print(f"\nTotal console errors: {len(err_log)}")
    for e in err_log[:5]: print(f"  ERR: {e}")
    print("=== TEST COMPLETE ===")

