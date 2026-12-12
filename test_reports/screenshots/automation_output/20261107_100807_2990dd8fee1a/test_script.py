async def run_test(page, output_dir, page_url):

    import asyncio
    err_log = []
    page.on("console", lambda msg: msg.type == "error" and err_log.append(msg.text[:150]))
    await page.set_viewport_size({"width": 1600, "height": 1000})
    BASE = "https://clinic-dashboard-83.preview.emergentagent.com"

    async def login(email, password):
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

    async def q(sel):
        return await page.query_selector(sel)

    async def exists(sel):
        return await q(sel) is not None

    # CALL NEXT flow
    await login("doctor@demo.com", "demo123")
    await page.goto(f"{BASE}/queue")
    await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=10000)
    await page.wait_for_timeout(2500)

    # Recall any skipped first to populate waiting
    recall_btns = await page.query_selector_all('[data-testid^="doctor-recall-"]')
    if recall_btns:
        await recall_btns[0].click(force=True)
        await page.wait_for_timeout(2500)
        # now there is a "Called" patient - skip them to put back in waiting via requeue
        card = await page.inner_text('[data-testid="doctor-current-card"]')
        print(f"after recall card: {card[:80].replace(chr(10),' | ')}")

    # Check if we have waiting
    wrs = await page.query_selector_all('[data-testid^="doctor-waiting-row-"]')
    card_txt = await page.inner_text('[data-testid="doctor-current-card"]')
    print(f"Waiting rows: {len(wrs)}; Card: {card_txt[:80].replace(chr(10),' | ')}")

    # If there's a Called patient but no waiting, start them directly
    if "Called" in card_txt:
        sb = await q('[data-testid="doctor-start-btn"]')
        if sb:
            await sb.click(force=True)
            await page.wait_for_timeout(2500)
            card_txt = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"START: 'In consultation' = {'In consultation' in card_txt}")
            # REFRESH PERSISTENCE
            await page.reload()
            await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=10000)
            await page.wait_for_timeout(2500)
            card_txt = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"REFRESH PERSISTENCE: 'In consultation' persists = {'In consultation' in card_txt}")
            # COMPLETE
            cb = await q('[data-testid="doctor-complete-btn"]')
            if cb:
                await cb.click(force=True)
                await page.wait_for_timeout(2500)
                card_txt = await page.inner_text('[data-testid="doctor-current-card"]')
                print(f"COMPLETE: 'No active patient' = {'No active patient' in card_txt}")

    # Attempt CALL NEXT if waiting and no active
    await page.wait_for_timeout(1500)
    cnb = await q('[data-testid="doctor-call-next-btn"]')
    if cnb:
        disabled = await cnb.is_disabled()
        print(f"doctor-call-next-btn disabled: {disabled}")
        if not disabled:
            await cnb.click(force=True)
            await page.wait_for_timeout(2500)
            card_txt = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"CALL NEXT: 'Called' = {'Called' in card_txt}")

    # ============ ROLE RULES ============
    print("\n=== ROLE RULES ===")
    await login("receptionist@demo.com", "demo123")
    await page.goto(f"{BASE}/queue")
    await page.wait_for_selector('[data-testid="queue-page"]', timeout=10000)
    await page.wait_for_timeout(2500)

    print(f"Default reception view: {await exists('[data-testid=reception-queue-view]')}")
    waiting_rows = await page.query_selector_all('[data-testid^="reception-waiting-row-"]')
    print(f"Reception waiting rows: {len(waiting_rows)}")
    if waiting_rows:
        tid = await waiting_rows[0].get_attribute("data-testid")
        ap = tid.replace("reception-waiting-row-", "")
        pri = await exists(f'[data-testid="reception-priority-{ap}"]')
        up = await exists(f'[data-testid="reception-up-{ap}"]')
        collect_exists = len(await page.query_selector_all('[data-testid^="collect-payment-"]')) > 0
        print(f"  priority={pri} up={up} has_collect_buttons_on_billing={collect_exists}")

    # Switch to doctor view
    await page.click('[data-testid="queue-view-doctor"]', force=True)
    await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=5000)
    await page.wait_for_timeout(2500)

    responses = []
    def on_response(r):
        if "/api/queue/" in r.url and r.request.method in ("POST", "PATCH"):
            responses.append((r.request.method, r.url.split("/api/queue/")[1][:60], r.status))
    page.on("response", on_response)

    cnb = await q('[data-testid="doctor-call-next-btn"]')
    if cnb and not await cnb.is_disabled():
        await cnb.click(force=True)
        await page.wait_for_timeout(2500)
        print(f"Receptionist CALL NEXT → responses: {responses}")
        print(f"  Got 403: {any(s == 403 for _,_,s in responses)}")
        print(f"  UI usable: {await exists('[data-testid=queue-page]')}")

    # Try specific row call
    responses.clear()
    wrs = await page.query_selector_all('[data-testid^="doctor-waiting-row-"]')
    if wrs:
        tid = await wrs[0].get_attribute("data-testid")
        ap = tid.replace("doctor-waiting-row-", "")
        dc = await q(f'[data-testid="doctor-call-{ap}"]')
        if dc:
            await dc.click(force=True)
            await page.wait_for_timeout(2500)
            print(f"Receptionist doctor-call-{ap} responses: {responses}")

    # ============ REGRESSION ============
    print("\n=== REGRESSION (doctor) ===")
    await login("doctor@demo.com", "demo123")
    for path in ["/billing", "/billing/new", "/appointments", "/dashboard"]:
        await page.goto(f"{BASE}{path}")
        await page.wait_for_load_state("networkidle")
        await page.wait_for_timeout(1500)
        has_content = await page.evaluate("() => document.body.innerText.length > 200")
        print(f"{path} → url={page.url.replace(BASE,'')}, hasContent={has_content}")

    pt = await q('[data-testid="profile-toggle"]')
    print(f"profile-toggle: {pt is not None}")
    if pt:
        await pt.click(force=True)
        await page.wait_for_timeout(600)
        for tid in ["profile-menu", "nav-team", "nav-subscription", "nav-settings", "logout-btn"]:
            print(f"  {tid}: {await exists(f'[data-testid={tid}]')}")

    print(f"\nConsole errors: {len(err_log)}")
    for e in err_log[:5]: print(f"  {e}")
    print("=== DONE ===")

