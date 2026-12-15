# TranTu OJ iOS wrapper

This package is a thin iOS shell for the existing production website. It deliberately does not reimplement the OJ, copy user data, create another database, or change the Render service.

- Website: https://trantuantu-online-judge.onrender.com/
- Container: Capacitor 8 / native iOS WKWebView
- App display name: TranTu OJ
- Bundle identifier placeholder: vn.trantu.oj (confirm ownership/availability before release)

## Build on a Mac

Install Node.js LTS, Xcode, and CocoaPods. Then:

```sh
cd mobile/ios-wrapper
npm install
npm run ios:add
npx cap open ios
```

For later web-entry changes:

```sh
npm run ios:sync
```

In Xcode, select the App target, choose a unique Bundle ID registered by the publisher, configure signing, run on a physical iPhone, and archive for TestFlight/App Store Connect.

## Important release notes

1. This wrapper redirects into the existing live website; website accounts, problem data, contests, submissions and judge processing remain on the existing backend.
2. Test authentication/session cookies, code editor keyboard behavior, file uploads, external links, downloads, back navigation, offline behavior and long-running submissions on real iPhones.
3. The current Render host may sleep or be unavailable; verify production uptime before review.
4. Apple Guideline 4.2 can reject apps that merely repackage a website. A wrapper build is a technical starting point, not a guarantee of App Store approval. Apple expects meaningful app-like value and complete functionality.
5. Publish a privacy policy and support contact, complete App Privacy disclosures, and provide App Review with a working demo account where required.
6. App Store signing and submission must be done by the adult account holder / legal publisher.

The native Xcode project is generated locally by `npx cap add ios`; this repository contains the wrapper source and build instructions, not a signed IPA.
