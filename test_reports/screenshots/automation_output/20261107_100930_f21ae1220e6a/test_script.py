async def run_test(page, output_dir, page_url):

    import asyncio
    await page.set_viewport_size({"width": 1600, "height": 1000})
    BASE = "https://clinic-dashboard-83.preview.emergentagent.com"

    async def login(email, password):
        try: await page.evaluate("fetch('/api/auth/logout', {method:'POST', credentials:'include'})")
        except: pass
        await page.goto(f"{BASE}/login")
        await page.wait_for_load_state("networkidle")
        await page.wait_for_timeout(500)
        await page.fill('input[type="email"]', email)
        await page.fill('input[type="password"]', password)
        await page.click('button[type="submit"]', force=True)
        await page.wait_for_url("**/dashboard**", timeout=10000)
        await page.wait_for_timeout(800)

    await login("receptionist@demo.com", "demo123")
    await page.goto(f"{BASE}/queue")
    await page.wait_for_selector('[data-testid="reception-queue-view"]', timeout=10000)
    await page.wait_for_timeout(2500)

    # Check-in a patient
    await page.fill('[data-testid="reception-patient-search"]', "TEST")
    await page.wait_for_timeout(1500)
    btns = await page.query_selector_all('[data-testid="reception-search-results"] button')
    if btns:
        await btns[0].click(force=True)
        await page.wait_for_timeout(3000)

    wrs = await page.query_selector_all('[data-testid^="reception-waiting-row-"]')
    print(f"Reception waiting rows after check-in: {len(wrs)}")

    # Switch to doctor view
    await page.click('[data-testid="queue-view-doctor"]', force=True)
    await page.wait_for_selector('[data-testid="doctor-queue-view"]', timeout=5000)
    await page.wait_for_timeout(2500)

    # Capture responses
    responses = []
    def on_response(r):
        if "/api/queue/" in r.url and r.request.method in ("POST", "PATCH"):
            responses.append((r.request.method, r.url.split(BASE)[-1][:80], r.status))
    page.on("response", on_response)

    # Try call-next
    cnb = await page.query_selector('[data-testid="doctor-call-next-btn"]')
    if cnb:
        disabled = await cnb.is_disabled()
        print(f"CALL NEXT btn disabled (should be False now): {disabled}")
        if not disabled:
            await cnb.click(force=True)
            await page.wait_for_timeout(2500)
            print(f"Receptionist CALL NEXT responses: {responses}")
            got_403 = any(s == 403 for _,_,s in responses)
            print(f"Got 403 on receptionist action: {got_403}")
            card = await page.inner_text('[data-testid="doctor-current-card"]')
            print(f"Card remains 'No active patient' (rejected): {'No active patient' in card}")

    # Also try doctor-call-<id>
    responses.clear()
    wrs_d = await page.query_selector_all('[data-testid^="doctor-waiting-row-"]')
    if wrs_d:
        tid = await wrs_d[0].get_attribute("data-testid")
        ap = tid.replace("doctor-waiting-row-", "")
        btn = await page.query_selector(f'[data-testid="doctor-call-{ap}"]')
        if btn:
            await btn.click(force=True)
            await page.wait_for_timeout(2500)
            print(f"Receptionist doctor-call-{ap} responses: {responses}")
            got_403 = any(s == 403 for _,_,s in responses)
            print(f"  got 403: {got_403}")

    # Also try doctor-skip-<id>
    responses.clear()
    if wrs_d:
        tid = await wrs_d[0].get_attribute("data-testid")
        ap = tid.replace("doctor-waiting-row-", "")
        btn = await page.query_selector(f'[data-testid="doctor-skip-{ap}"]')
        if btn:
            await btn.click(force=True)
            await page.wait_for_timeout(2500)
            print(f"Receptionist doctor-skip-{ap} responses: {responses}")

    # Verify UI still usable after 403s
    print(f"UI still on queue page: {await page.is_visible('[data-testid=queue-page]')}")
    print(f"Toggle still works: {await page.is_visible('[data-testid=queue-view-toggle]')}")

    # Cleanup: switch back to reception and cancel the check-in
    await page.click('[data-testid="queue-view-reception"]', force=True)
    await page.wait_for_timeout(1500)
    wrs = await page.query_selector_all('[data-testid^="reception-waiting-row-"]')
    if wrs:
        tid = await wrs[0].get_attribute("data-testid")
        ap = tid.replace("reception-waiting-row-", "")
        cancel_btn = await page.query_selector(f'[data-testid="reception-cancel-{ap}"]')
        if cancel_btn:
            await cancel_btn.click(force=True)
            await page.wait_for_timeout(1500)
            print("Cleanup: cancelled test check-in")

    print("=== DONE ===")

