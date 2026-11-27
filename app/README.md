# Parent app (Person C)

Android, Kotlin + Jetpack Compose. Create the project here with Android Studio
(New Project -> Empty Activity, package `com.smartdoll.parent`).

## Planned layers

```
ui/        screens (pairing, subjects, progress)  ->  calls domain/
domain/    plain Kotlin: models and use cases      ->  depends on nothing
data/ble/  BLE client: scan, pair, read/write the GATT characteristics
```

The BLE data format is defined in `docs/protocol.md`.
