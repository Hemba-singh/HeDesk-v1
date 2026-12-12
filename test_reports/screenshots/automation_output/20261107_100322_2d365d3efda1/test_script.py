async def run_test(page, output_dir, page_url):

    import asyncio

    page.on("console", lambda msg: msg.type == "error" and print(f"CONSOLE ERROR: {msg.text}"))
    await page.set_viewport_size({"width": 1600, "height": 1000})

    async def login(email, password):
        await page.goto("https://clinic-dashboard-83.preview.emergentagent.com/login")
        await page.wait_for_load_state("networkidle")
        await page.fill('input[type="email"]', email)
        await page.fill('input[type="password"]', password)
        await page.click('button[type="submit"]', force=True)
        await page.wait_for_url("**/dashboard**", timeout=10000)

    # ===== TEST 1: Doctor view loads =====
    try:
        await login("doctor@demo.com", "demo123")
        await page.goto("https://clinic-dashboard-83.preview.emergentagent.com/queue")
        await page.wait_for_selector('[data-testid="queue-page"]', timeout=10000)
        await page.wait_for_timeout(2000)
        toggle = await page.is_visible('[data-testid="queue-view-toggle"]')
        doctor_btn = await page.is_visible('[data-testid="queue-view-doctor"]')
        reception_btn = await page.is_visible('[data-testid="queue-view-reception"]')
        live = await page.inner_text('[data-testid="queue-page"]')
        current_card = await page.is_visible('[data-testid="doctor-current-card"]')
        print(f"TEST1 doctor view loads: toggle={toggle}, doctor_btn={doctor_btn}, reception_btn={reception_btn}, current_card={current_card}, has_live={'Live' in live or 'Syncing' in live}")
    except Exception as e:
        print(f"TEST1 FAIL: {e}")

    await page.screenshot(path="/app/test_reports/screenshots/automation_output/20261107_100322_2d365d3efda1/queue_doctor.jpeg", type="jpeg", quality=40, full_page=False)
    print("Took screenshot")

