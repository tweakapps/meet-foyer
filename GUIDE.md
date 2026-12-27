# How to install Foyer

There are two lists: one for iPhone and one for Apple TV.

iPhone:
```
https://raw.githubusercontent.com/tweakapps/meet-foyer/main/apps.json
```
Apple TV:
```
https://raw.githubusercontent.com/tweakapps/meet-foyer/main/apps-tv.json
```

If you added Foyer before, your iPhone list still works. Add the Apple TV list once.

## Add Foyer in Null (NullSign)
1. Open NullSign and go to the app sources.
2. Add a source and paste the iPhone address.
3. If you have an Apple TV, add the Apple TV address as a second source.

## Add Foyer in ESign
1. Open ESign and go to App Store.
2. Tap App Source, then +.
3. Paste the iPhone address and add it.

## Install on iPhone
1. Open the Foyer source and get the newest version.
2. Tap Install. Your iPhone asks you to confirm.

## Install on Apple TV with Null
1. Connect your iPhone and Apple TV to the same Wi-Fi.
2. On Apple TV, open Settings > Remotes and Devices > Remote App and Devices. Leave that screen open.
3. On iPhone, open NullSign > Settings > Apple TV. Tap your TV and enter the code it shows. You do this once.
4. In NullSign, open Settings > Certificates and add your Apple TV certificate. The iPhone one doesn't work for Apple TV.
5. Open the Foyer source for Apple TV and tap Get.
6. In the Signer tab, tap Sign, then Start Signing. Keep NullSign open until it says On Apple TV.

## Update
Install the new version over the old one. Don't delete Foyer first: deleting it removes your sign-ins and settings.

After updating to build 9, you may need to sign in to Trakt once more.

## If it doesn't install
- Check that you chose the right one. The iPhone app doesn't install on Apple TV, and the Apple TV app doesn't install on iPhone.
- Foyer needs iOS 26 or tvOS 26, or newer.
- Your certificate has to include your device. If the device is new, ask the person who gave you Foyer.
- Apple TV not found: wake it, open Remote App and Devices again, and check that both devices are on the same Wi-Fi.
- "Choose a certificate whose provisioning profile includes tvOS": choose your Apple TV certificate.
- Still not working? Send a picture of the message to the person who gave you Foyer.

## Signing it yourself
The direct links to both files are on the [first page](README.md).
