
import csv
import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


RESULTS_DIR = Path("results")
WAIT_SECONDS = 15
SCREENING_WAIT_SECONDS = 3

# Known infrastructure and resource-delivery domains.
INFRASTRUCTURE_DOMAINS = {
    "gstatic.com",
    "googleapis.com",
    "fbcdn.net",
    "akamai.net",
    "akamaiedge.net",
    "amazonaws.com",
}


def is_infrastructure_domain(domain):
    domain = domain.lower().strip(".")

    return any(
        domain == blocked
        or domain.endswith("." + blocked)
        for blocked in INFRASTRUCTURE_DOMAINS
    )


def screen_login_requirement(browser, domain):
    """
    Returns:
        (True, reason): Login appears to be required.
        (False, reason): No strong login requirement detected.
        (None, reason): Screening was inconclusive.
    """

    context = None

    try:
        context = browser.new_context()
        page = context.new_page()

        page.goto(
            "https://" + domain,
            wait_until="domcontentloaded",
            timeout=20000
        )

        time.sleep(SCREENING_WAIT_SECONDS)

        current_url = page.url
        parsed_url = urlparse(current_url)

        # Check whether the homepage redirected to a login page.
        login_path = re.search(
            r"/(login|log-in|signin|sign-in|authenticate|auth/login)(/|$)",
            parsed_url.path,
            re.IGNORECASE
        )

        if login_path:
            return True, "Redirected to a login/authentication page"

        # Check for a visible password field.
        password_fields = page.locator('input[type="password"]')

        for i in range(password_fields.count()):
            if password_fields.nth(i).is_visible():
                return True, "Visible password field detected"

        # Check the visible page text for strong login-wall messages.
        try:
            body_text = page.locator("body").inner_text(
                timeout=5000
            ).lower()
        except Exception:
            body_text = ""

        login_phrases = [
            "log in to continue",
            "sign in to continue",
            "login required",
            "you must log in",
            "you must sign in",
            "log in to view",
            "sign in to view",
            "log in to see",
            "sign in to see",
            "create an account to continue",
            "log in to access this page",
            "sign in to access this page",
            "you need to log in",
            "you need to sign in"
        ]

        for phrase in login_phrases:
            if phrase in body_text:
                return True, "Page displays a login-required message"

        # Check dialogs separately for login walls.
        for frame in page.frames:
            try:
                dialogs = frame.get_by_role("dialog")

                for i in range(dialogs.count()):
                    dialog_text = dialogs.nth(i).inner_text(
                        timeout=2000
                    ).lower()

                    if (
                        "sign in to x" in dialog_text
                        and "create your account" in dialog_text
                    ):
                        return True, "Login-required dialog detected"

                    if any(
                        phrase in dialog_text
                        for phrase in login_phrases
                    ):
                        return True, "Login-required dialog detected"

            except Exception:
                continue

        return False, "No strong login requirement detected"

    except Exception as error:
        return None, f"Could not complete screening: {str(error)[:100]}"

    finally:
        if context:
            context.close()


def load_websites(browser):
    csv_files = list(Path(".").glob("*.csv"))

    if len(csv_files) != 1:
        print(
            f"Expected exactly one CSV file, "
            f"but found {len(csv_files)}."
        )
        return []

    tranco_file = csv_files[0]
    print("Detected Tranco file:", tranco_file)

    websites = []

    with open(tranco_file, newline="", encoding="utf-8") as file:
        reader = csv.reader(file)

        for row in reader:
            if len(row) < 2:
                continue

            rank = row[0].strip()
            domain = row[1].strip().lower()

            if rank.isdigit() and domain:
                websites.append((int(rank), domain))

    if not websites:
        print("No valid Tranco entries found.")
        return []

    print("Total websites loaded:", len(websites))

    while True:
        try:
            start = int(input("\nStarting Tranco rank: "))
            end = int(input("Ending Tranco rank: "))

            if start < 1 or end < start:
                print("Invalid range. Please try again.")
                continue

            break

        except ValueError:
            print("Please enter valid numbers.")

    selected_range = [
        (rank, domain)
        for rank, domain in websites
        if start <= rank <= end
    ]

    if not selected_range:
        print("No websites found in that ranking range.")
        return []

    eligible = []
    skipped_infrastructure = []

    for rank, domain in selected_range:
        if is_infrastructure_domain(domain):
            skipped_infrastructure.append(
                (rank, domain, "Known infrastructure domain")
            )
        else:
            eligible.append((rank, domain))

    # Screen remaining websites for login requirements.
    print("\nScreening websites for login requirements...")
    print("This may take a few moments.")

    available = []
    skipped_login = []
    inconclusive = []

    for rank, domain in eligible:
        print(f"Checking {rank}. {domain}...", end=" ")

        requires_login, reason = screen_login_requirement(
            browser,
            domain
        )

        if requires_login is True:
            skipped_login.append((rank, domain, reason))
            print("LOGIN REQUIRED")

        elif requires_login is None:
            inconclusive.append((rank, domain, reason))
            available.append((rank, domain))
            print("INCONCLUSIVE - kept for manual review")

        else:
            available.append((rank, domain))
            print("Passed")

    # Display screening results.
    print("\n" + "=" * 60)
    print("WEBSITE SCREENING RESULTS")
    print("=" * 60)

    print("\nSkipped infrastructure domains:")

    if skipped_infrastructure:
        for rank, domain, reason in skipped_infrastructure:
            print(f"{rank}. {domain} - {reason}")
    else:
        print("None detected.")

    print("\nSkipped login-required websites:")

    if skipped_login:
        for rank, domain, reason in skipped_login:
            print(f"{rank}. {domain} - {reason}")
    else:
        print("None detected.")

    print("\nWebsites requiring manual review:")

    if inconclusive:
        for rank, domain, reason in inconclusive:
            print(f"{rank}. {domain} - {reason}")
    else:
        print("None.")

    print("\nRemaining websites for manual review:")

    if not available:
        print("No websites remain after screening.")
        return []

    for rank, domain in available:
        print(f"{rank}. https://{domain}")

    print("\nThese websites have NOT been security-verified.")
    print("Login screening is automated and may not detect every login wall.")
    print("Review each domain before approving it.")

    selection = input(
        "\nEnter the Tranco ranks you approve, separated by commas: "
    )

    approved = []

    eligible_by_rank = {
        rank: domain for rank, domain in available
    }

    for value in selection.split(","):
        try:
            rank = int(value.strip())

            if rank in eligible_by_rank:
                url = "https://" + eligible_by_rank[rank]

                if url not in approved:
                    approved.append(url)
            else:
                print(
                    f"Rank {rank} is not in the eligible list "
                    "and was not selected."
                )

        except ValueError:
            continue

    print(f"\nApproved websites: {len(approved)}")

    return approved


def get_cookies(context):
    results = {}

    for cookie in context.cookies():
        key = (cookie["name"], cookie["domain"], cookie["path"])

        results[key] = {
            "name": cookie["name"],
            "domain": cookie["domain"],
            "path": cookie["path"],
            "expires": cookie["expires"],
            "httpOnly": cookie["httpOnly"],
            "secure": cookie["secure"],
            "sameSite": cookie["sameSite"]
        }

    return results


def compare_cookies(before, after):
    before_keys = set(before)
    after_keys = set(after)

    common = before_keys & after_keys

    return {
        "added": [after[k] for k in after_keys - before_keys],
        "removed": [before[k] for k in before_keys - after_keys],
        "changed": [
            {"before": before[k], "after": after[k]}
            for k in common if before[k] != after[k]
        ]
    }


def detect_banner(page):
    for frame in page.frames:
        try:
            text = frame.locator("body").inner_text(timeout=2000).lower()

            if (
                "cookie" in text
                or "consent" in text
                or "privacy preferences" in text
            ):
                return True

        except Exception:
            continue

    return False


def find_consent_button(page, decision):
    if decision == "reject":
        pattern = re.compile(
            r"^(reject all|reject all cookies|"
            r"reject optional cookies|decline all|"
            r"deny all|only allow necessary cookies)$",
            re.IGNORECASE
        )
    else:
        pattern = re.compile(
            r"^(accept all|accept all cookies|"
            r"allow all|agree to all|"
            r"accept cookies)$",
            re.IGNORECASE
        )

    matches = []

    for frame in page.frames:
        try:
            buttons = frame.get_by_role("button", name=pattern)

            for i in range(buttons.count()):
                button = buttons.nth(i)

                if button.is_visible():
                    matches.append(button)

        except Exception:
            continue

    if len(matches) == 1:
        return matches[0]

    return None


def run_test(browser, website, decision):
    print("\n" + "=" * 55)
    print("Website:", website)
    print("Requested decision:", decision.upper())
    print("=" * 55)

    context = browser.new_context(accept_downloads=False)
    page = context.new_page()

    first_party_host = urlparse(website).hostname

    requests = []
    phase = {"name": "before_consent"}

    def record_request(request):
        host = urlparse(request.url).hostname

        if host:
            requests.append({
                "timestamp": datetime.now().isoformat(),
                "phase": phase["name"],
                "hostname": host,
                "method": request.method,
                "resource_type": request.resource_type,
                "is_different_hostname": host != first_party_host
            })

    page.on("request", record_request)

    try:
        page.goto(
            website,
            wait_until="domcontentloaded",
            timeout=45000
        )

        print("\nWebsite loaded:", page.url)

        print("Waiting for the page to settle...")
        time.sleep(WAIT_SECONDS)

        banner_detected = detect_banner(page)

        before_cookies = get_cookies(context)

        before_requests = [
            r for r in requests
            if r["phase"] == "before_consent"
        ]

        print("\nBanner detected:", banner_detected)

        button = find_consent_button(page, decision)

        action_method = "manual"
        actual_action = "unavailable"
        consent_option_found = button is not None

        phase["name"] = "after_consent"

        if button:
            try:
                print(
                    "\nAutomatically identified the requested button."
                )

                button.click(timeout=5000)

                action_method = "automatic"
                actual_action = (
                    "rejected" if decision == "reject"
                    else "accepted"
                )

                print("Automatically selected:", decision.upper())

            except Exception:
                button = None

        if not button:
            print("\n" + "!" * 50)

            if banner_detected:
                print("CONSENT BUTTON NOT IDENTIFIED.")
            else:
                print("NO COOKIE BANNER DETECTED.")

            print("MANUAL ACTION REQUIRED.")
            print(
                "Please inspect the browser and manually select "
                + decision.upper()
                + " if that option is available."
            )

            print(
                "If the requested option is unavailable, "
                "do not select a different option."
            )

            print("!" * 50)

            while True:
                input(
                    "\nAfter inspecting the browser and making "
                    "your choice, press ENTER to continue."
                )

                actual_action = input(
                    "What action did you perform? "
                    "(accepted/denied/customized/unavailable/other): "
                ).strip().lower()

                if actual_action in [
                    "accepted",
                    "denied",
                    "customized",
                    "unavailable",
                    "other"
                ]:
                    break

                print("Please enter one of the listed options.")

        print("\nAction recorded:", actual_action)
        print("Action method:", action_method)

        print("\nMonitoring activity after consent...")
        time.sleep(WAIT_SECONDS)

        after_cookies = get_cookies(context)

        after_requests = [
            r for r in requests
            if r["phase"] == "after_consent"
        ]

        changes = compare_cookies(
            before_cookies,
            after_cookies
        )

        before_external = [
            r for r in before_requests
            if r["is_different_hostname"]
        ]

        after_external = [
            r for r in after_requests
            if r["is_different_hostname"]
        ]

        results = {
            "website": website,
            "date": datetime.now().isoformat(),
            "intended_decision": decision,
            "actual_action": actual_action,
            "action_method": action_method,
            "banner_detected": banner_detected,
            "consent_option_found": consent_option_found,

            "before_consent": {
                "total_requests": len(before_requests),
                "different_hostname_requests": len(before_external),
                "unique_external_hosts": len(set(
                    r["hostname"] for r in before_external
                )),
                "cookies": list(before_cookies.values()),
                "requests": before_requests
            },

            "after_consent": {
                "total_requests": len(after_requests),
                "different_hostname_requests": len(after_external),
                "unique_external_hosts": len(set(
                    r["hostname"] for r in after_external
                )),
                "cookies": list(after_cookies.values()),
                "requests": after_requests
            },

            "cookie_changes": changes
        }

        RESULTS_DIR.mkdir(exist_ok=True)

        safe_name = urlparse(website).hostname.replace(".", "_")

        filename = (
            RESULTS_DIR
            / f"{safe_name}_{decision}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        )

        with open(filename, "w", encoding="utf-8") as file:
            json.dump(results, file, indent=4)

        print("\n========== TEST RESULTS ==========")
        print("Website:", website)
        print("Decision:", actual_action)
        print("Method:", action_method)
        print("Before-consent requests:", len(before_requests))
        print("After-consent requests:", len(after_requests))
        print("Cookies added:", len(changes["added"]))
        print("Cookies removed:", len(changes["removed"]))
        print("Cookies changed:", len(changes["changed"]))
        print("Saved:", filename)

    except Exception as error:
        print("\nWebsite test failed:", error)

    finally:
        context.close()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)

        try:
            websites = load_websites(browser)

            if not websites:
                print("No approved websites to test.")
                return

            print("\nAPPROVED WEBSITES:", len(websites))

            for website in websites:
                print("\nStarting tests for:", website)

                run_test(browser, website, "reject")
                run_test(browser, website, "accept")

        finally:
            browser.close()

    print("\nAll website tests completed.")


if __name__ == "__main__":
    main()
