# TranTu OJ Mobile

Flutter client for the existing TranTu OJ Flask backend.

## Scope in this first foundation
- Vietnamese iOS-first interface
- Login and registration using the existing `/api/login` and `/api/register` endpoints
- Persistent session cookies
- Public problem catalogue and problem detail
- C++ source editor and submission through `/api/submit`
- Personal submission history through `/api/submissions?scope=history`

The app reuses the current production backend at `https://trantuantu-online-judge.onrender.com`. It does not create a second user database or copy the problem bank.

## Run locally
Install Flutter (stable) and Xcode on a Mac, then:

```sh
cd mobile/trantu_oj
flutter create --platforms=ios .
flutter pub get
flutter run
```

For a physical iPhone, enable Developer Mode and trust the development signing identity in Xcode. Set the iOS bundle identifier to a unique identifier owned by the app publisher before archiving.

## App Store release checklist
1. Choose and register the final Bundle ID in the Apple Developer account.
2. Add app icon and App Store screenshots.
3. Publish a privacy policy and accurately complete App Privacy details.
4. Test login, logout, problem browsing, submissions, and session expiry on physical devices.
5. Configure signing in Xcode and upload an archive through Xcode Organizer.
6. Submit the build for App Review.

Apple Developer membership and App Store submission must be completed by the adult account holder / legal publisher. No signing certificate, provisioning profile, or App Store submission is included in this source foundation.
