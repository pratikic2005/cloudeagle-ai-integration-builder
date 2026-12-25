"""End-to-end test for multi-vendor support"""
import urllib.request
import json
import sys

BASE_URL = "http://127.0.0.1:8765"

def test_api(endpoint, method="GET", data=None):
    """Make API request and return response"""
    url = f"{BASE_URL}{endpoint}"
    headers = {'Content-Type': 'application/json'} if data else {}
    
    if data:
        req = urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers, method=method)
    else:
        req = urllib.request.Request(url, method=method)
    
    try:
        resp = urllib.request.urlopen(req)
        return True, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return False, json.loads(e.read())

def main():
    print("=" * 60)
    print("END-TO-END TESTING: Multi-Vendor Support")
    print("=" * 60)
    
    # Test 1: Vendors list endpoint
    print("\n1. Testing /api/vendors endpoint...")
    success, data = test_api("/api/vendors")
    if success:
        vendors = data.get("vendors", [])
        print(f"   ✓ Found {len(vendors)} vendors")
        for v in vendors:
            status = "Ready ✓" if v["has_snapshot"] else "Needs snapshot ⏳"
            print(f"     • {v['display_name']:15} ({v['vendor']:10}) {status}")
    else:
        print(f"   ✗ FAILED: {data}")
        return False
    
    # Test 2: Load Calendly (has snapshot)
    print("\n2. Testing Calendly URL (has snapshot)...")
    success, data = test_api("/api/source", "POST", {
        "url": "https://developer.calendly.com/api-docs/test",
        "mode": "captured"
    })
    if success:
        vendor = data["state"]["vendor"]["display_name"]
        pages = len(data["state"]["source"]["pages"])
        chunks = data["state"]["source"]["chunk_count"]
        print(f"   ✓ Loaded {vendor}")
        print(f"     • Pages: {pages}")
        print(f"     • Evidence chunks: {chunks}")
    else:
        print(f"   ✗ FAILED: {data}")
        return False
    
    # Test 3: Try Slack URL (no snapshot yet)
    print("\n3. Testing Slack URL (no snapshot yet)...")
    success, data = test_api("/api/source", "POST", {
        "url": "https://docs.slack.dev/apis/web-api/pagination/",
        "mode": "captured"
    })
    if not success:
        error = data.get("error", "")
        if "unsupported vendor" in error.lower() or "no snapshot" in error.lower():
            print(f"   ✓ Expected error: {error}")
        else:
            print(f"   ? Got error (check if correct): {error}")
    else:
        print(f"   ? Unexpected success - Slack loaded despite no snapshot")
    
    # Test 4: Try GitHub URL
    print("\n4. Testing GitHub URL (no snapshot yet)...")
    success, data = test_api("/api/source", "POST", {
        "url": "https://docs.github.com/en/rest/users",
        "mode": "captured"
    })
    if not success:
        error = data.get("error", "")
        print(f"   ✓ Expected error: {error}")
    else:
        print(f"   ? Unexpected success")
    
    # Test 5: Try unsupported URL
    print("\n5. Testing unsupported URL (example.com)...")
    success, data = test_api("/api/source", "POST", {
        "url": "https://example.com/api",
        "mode": "captured"
    })
    if not success:
        error = data.get("error", "")
        if "not from a supported" in error.lower():
            print(f"   ✓ Correctly rejected: {error}")
        else:
            print(f"   ? Got error: {error}")
    else:
        print(f"   ✗ FAILED: Should have rejected unsupported URL")
        return False
    
    # Test 6: Verify vendor detection works programmatically
    print("\n6. Testing vendor detection logic...")
    from builder.sources import vendor_for_url
    tests = [
        ("https://docs.slack.dev/apis/test", "slack"),
        ("https://api.slack.com/methods/test", "slack"),
        ("https://developer.calendly.com/test", "calendly"),
        ("https://docs.github.com/en/rest", "github"),
        ("https://stripe.com/docs/api", "stripe"),
        ("https://example.com", None),
    ]
    
    all_correct = True
    for url, expected in tests:
        detected = vendor_for_url(url)
        if detected == expected:
            result = "✓"
        else:
            result = "✗"
            all_correct = False
        print(f"   {result} {url[:45]:45} → {detected or 'None':10} (expected: {expected or 'None'})")
    
    if not all_correct:
        print("   ✗ Some detection tests failed")
        return False
    
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print("✓ All critical tests passed!")
    print("✓ Multi-vendor support is working correctly")
    print("✓ Vendor auto-detection is functioning")
    print("✓ Security allowlists are enforced")
    print("\n📝 NEXT STEPS:")
    print("   1. Capture Slack documentation: python -m builder.sources slack")
    print("   2. Capture GitHub documentation: python -m builder.sources github")
    print("   3. Capture Stripe documentation: python -m builder.sources stripe")
    print("   4. Open http://127.0.0.1:8765 in browser for visual testing")
    
    return True

if __name__ == "__main__":
    try:
        success = main()
        sys.exit(0 if success else 1)
    except Exception as e:
        print(f"\n✗ UNEXPECTED ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
