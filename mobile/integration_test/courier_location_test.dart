import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:geolocator/geolocator.dart';
import 'package:integration_test/integration_test.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';
import 'package:sofra_client/features/courier/data/courier_location_stream.dart';

/// On-device checks for what a host-side test cannot reach: the real
/// geolocation plugin, the real permission grant, the real location service and
/// the real Android app lifecycle.
///
/// Run through `tool/android_field_checks.sh`, which installs the app, grants
/// the permission, injects positions and moves the app to the background at the
/// moments this test announces. Without that driver the movement test fails
/// honestly (no mock positions are used anywhere here).
void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('a granted permission gives a fresh, accurate device fix', (
    tester,
  ) async {
    expect(
      await Geolocator.isLocationServiceEnabled(),
      isTrue,
      reason: 'the location service must be on for this check',
    );

    final permission = await Geolocator.checkPermission();
    expect(
      permission == LocationPermission.whileInUse ||
          permission == LocationPermission.always,
      isTrue,
      reason:
          'grant the permission first: adb shell pm grant '
          'com.sofra.sofra_client android.permission.ACCESS_FINE_LOCATION',
    );

    // A 45 s deadline instead of the 15 s product default: on an emulator the
    // fused provider may wait for the next injected fix before answering, and
    // this check is about the platform path, not about the UX deadline.
    final fix = await const DeviceLocationSource(
      timeout: Duration(seconds: 45),
    ).current();
    final accuracy = fix.accuracyM;
    final capturedAt = fix.capturedAt;
    expect(accuracy, isNotNull, reason: 'the platform must report accuracy');
    expect(accuracy!, lessThanOrEqualTo(100));
    expect(
      capturedAt,
      isNotNull,
      reason: 'the platform must report a timestamp',
    );
    final age = DateTime.now().toUtc().difference(capturedAt!.toUtc()).abs();
    expect(
      age,
      lessThan(const Duration(minutes: 2)),
      reason: 'a cached fix older than two minutes must not pass',
    );
    // ignore: avoid_print
    print(
      'SOFRA_FIX lat=${fix.latitude.toStringAsFixed(6)} '
      'lon=${fix.longitude.toStringAsFixed(6)} '
      'accuracy_m=${accuracy.toStringAsFixed(1)} age_s=${age.inSeconds}',
    );
  });

  testWidgets('movement produces new fixes and a backgrounded app stops them', (
    tester,
  ) async {
    final fixes = <GeoFix>[];
    final subscription = const DeviceCourierLocationStream().positions().listen(
      fixes.add,
    );
    addTearDown(subscription.cancel);

    // 1) Movement: the driver injects a new position every ten seconds (a
    // faster loop is throttled by the platform and starves the app instead).
    await _waitUntil(
      () => _distinctPositions(fixes) >= 3,
      const Duration(minutes: 2),
    );
    expect(
      _distinctPositions(fixes),
      greaterThanOrEqualTo(3),
      reason: 'no movement observed: is tool/android_field_checks.sh running?',
    );
    final firstAccuracy = fixes.first.accuracyM;
    expect(firstAccuracy, isNotNull);
    for (final fix in fixes) {
      expect(fix.capturedAt!.isUtc, isTrue);
    }
    // ignore: avoid_print
    print(
      'SOFRA_MOVEMENT fixes=${fixes.length} distinct=${_distinctPositions(fixes)}',
    );

    // 2) Background: the driver presses HOME when it reads this marker.
    // ignore: avoid_print
    print('SOFRA_READY_FOR_BACKGROUND');
    await _waitUntil(
      () => _lifecycleIs(AppLifecycleState.paused),
      const Duration(seconds: 45),
    );
    final atPause = fixes.length;
    await Future<void>.delayed(const Duration(seconds: 20));
    // Foreground-only by design: no new position reaches the app while paused.
    expect(
      fixes.length,
      atPause,
      reason: 'the app received fixes while it was in the background',
    );

    // 3) Foreground again: the driver re-opens the app for this marker.
    // ignore: avoid_print
    print('SOFRA_READY_FOR_FOREGROUND');
    await _waitUntil(
      () => _lifecycleIs(AppLifecycleState.resumed),
      const Duration(seconds: 45),
    );
    final beforeResume = fixes.length;
    await _waitUntil(
      () => fixes.length > beforeResume,
      const Duration(minutes: 1),
    );
    expect(
      fixes.length,
      greaterThan(beforeResume),
      reason: 'tracking did not resume after returning to the foreground',
    );
    // ignore: avoid_print
    print('SOFRA_RESUMED fixes=${fixes.length}');
  });
}

bool _lifecycleIs(AppLifecycleState state) =>
    WidgetsBinding.instance.lifecycleState == state;

int _distinctPositions(List<GeoFix> fixes) {
  final seen = <String>{
    for (final fix in fixes)
      '${fix.latitude.toStringAsFixed(5)},${fix.longitude.toStringAsFixed(5)}',
  };
  return seen.length;
}

/// Polls [condition] in real time. Integration tests use a live binding, so the
/// delay is a real wait, not a fake timer.
Future<void> _waitUntil(bool Function() condition, Duration timeout) async {
  final deadline = DateTime.now().add(timeout);
  while (!condition() && DateTime.now().isBefore(deadline)) {
    await Future<void>.delayed(const Duration(milliseconds: 250));
  }
}
