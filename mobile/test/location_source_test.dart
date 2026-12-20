import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:geolocator/geolocator.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';

import 'support/fakes.dart';

class _FakePlatform implements LocationPlatform {
  _FakePlatform({
    this.serviceEnabled = true,
    this.permission = LocationPermission.whileInUse,
    this.onRequest,
    this.fix,
    this.fixes,
    this.throws,
  });

  bool serviceEnabled;
  LocationPermission permission;
  LocationPermission? onRequest;
  GeoFix? fix;

  /// When set, each read returns the next entry (the last one repeats).
  List<GeoFix>? fixes;
  Object? throws;
  int requestCount = 0;
  int fixReads = 0;
  int locationSettingsOpened = 0;
  int appSettingsOpened = 0;

  @override
  Future<bool> isServiceEnabled() async => serviceEnabled;

  @override
  Future<LocationPermission> checkPermission() async => permission;

  @override
  Future<LocationPermission> requestPermission() async {
    requestCount += 1;
    if (onRequest != null) permission = onRequest!;
    return permission;
  }

  @override
  Future<GeoFix> currentFix({required Duration timeout}) async {
    if (throws != null) throw throws!;
    fixReads += 1;
    final sequence = fixes;
    if (sequence != null && sequence.isNotEmpty) {
      final index = (fixReads - 1).clamp(0, sequence.length - 1);
      return sequence[index];
    }
    return fix!;
  }

  @override
  Future<bool> openLocationSettings() async {
    locationSettingsOpened += 1;
    return true;
  }

  @override
  Future<bool> openAppSettings() async {
    appSettingsOpened += 1;
    return true;
  }
}

GeoFix _fix({DateTime? capturedAt, double? accuracyM}) => GeoFix(
  latitude: 31.9539,
  longitude: 35.9106,
  accuracyM: accuracyM ?? 8.5,
  capturedAt: capturedAt ?? DateTime.now().toUtc(),
);

void main() {
  test('returns the device fix with accuracy when permission is granted', () async {
    final platform = _FakePlatform(fix: _fix());
    final source = DeviceLocationSource(platform: platform);

    final fix = await source.current();

    expect(source.isDeviceLocation, isTrue);
    expect(fix.latitude, 31.9539);
    expect(fix.accuracyM, 8.5);
    expect(platform.requestCount, 0);
  });

  test('asks once when permission is denied and succeeds afterwards', () async {
    final platform = _FakePlatform(
      permission: LocationPermission.denied,
      onRequest: LocationPermission.whileInUse,
      fix: _fix(),
    );

    final fix = await DeviceLocationSource(platform: platform).current();

    expect(platform.requestCount, 1);
    expect(fix.latitude, 31.9539);
  });

  test('explains a refusal that can be granted later', () async {
    final platform = _FakePlatform(
      permission: LocationPermission.denied,
      onRequest: LocationPermission.denied,
    );

    await expectLater(
      DeviceLocationSource(platform: platform).current(),
      throwsA(
        isA<LocationUnavailableException>().having(
          (error) => error.message,
          'message',
          DeviceLocationSource.permissionDeniedMessage,
        ),
      ),
    );
  });

  test('explains a permanently blocked permission', () async {
    final platform = _FakePlatform(permission: LocationPermission.deniedForever);

    await expectLater(
      DeviceLocationSource(platform: platform).current(),
      throwsA(
        isA<LocationUnavailableException>().having(
          (error) => error.message,
          'message',
          DeviceLocationSource.permissionBlockedMessage,
        ),
      ),
    );
    expect(platform.requestCount, 0);
  });

  test('reports a disabled location service without asking for permission', () async {
    final platform = _FakePlatform(serviceEnabled: false);

    await expectLater(
      DeviceLocationSource(platform: platform).current(),
      throwsA(
        isA<LocationUnavailableException>().having(
          (error) => error.message,
          'message',
          DeviceLocationSource.serviceDisabledMessage,
        ),
      ),
    );
    expect(platform.requestCount, 0);
  });

  test('reports a timeout instead of hanging checkout', () async {
    final platform = _FakePlatform(throws: TimeoutException('no fix'));

    await expectLater(
      DeviceLocationSource(platform: platform).current(),
      throwsA(
        isA<LocationUnavailableException>().having(
          (error) => error.message,
          'message',
          DeviceLocationSource.timeoutMessage,
        ),
      ),
    );
  });

  test('rejects a cached fix that is older than the allowed age', () async {
    final platform = _FakePlatform(
      fix: _fix(capturedAt: DateTime.now().toUtc().subtract(const Duration(hours: 3))),
    );

    await expectLater(
      DeviceLocationSource(platform: platform).current(),
      throwsA(
        isA<LocationUnavailableException>().having(
          (error) => error.message,
          'message',
          DeviceLocationSource.staleFixMessage,
        ),
      ),
    );
  });

  test('rejects a null-island or out-of-range fix', () async {
    final platform = _FakePlatform(
      fix: const GeoFix(latitude: 0, longitude: 0),
    );

    await expectLater(
      DeviceLocationSource(platform: platform).current(),
      throwsA(
        isA<LocationUnavailableException>().having(
          (error) => error.message,
          'message',
          DeviceLocationSource.invalidFixMessage,
        ),
      ),
    );
  });

  test('checkout defaults to the device source, never fixed coordinates', () {
    final model = ChatViewModel(FakeCatalogRepository());

    expect(model.locationIsDevice, isTrue);
    expect(const ConfiguredLocationSource().isDeviceLocation, isFalse);
  });

  test('a coarse first reading is retried once for a precise fix', () async {
    final platform = _FakePlatform(
      fixes: [_fix(accuracyM: 900), _fix(accuracyM: 12)],
    );

    final fix = await DeviceLocationSource(platform: platform).current();

    expect(platform.fixReads, 2);
    expect(fix.accuracyM, 12);
  });

  test('keeps the better of two weak readings without a third call', () async {
    final platform = _FakePlatform(
      fixes: [_fix(accuracyM: 400), _fix(accuracyM: 250)],
    );

    await expectLater(
      DeviceLocationSource(platform: platform).current(),
      throwsA(
        isA<LocationUnavailableException>()
            .having(
              (error) => error.message,
              'message',
              DeviceLocationSource.weakAccuracyMessage,
            )
            .having(
              (error) => error.kind,
              'kind',
              LocationFailureKind.weakAccuracy,
            ),
      ),
    );
    expect(platform.fixReads, 2);
  });

  test('a fix without reported accuracy is accepted', () async {
    final platform = _FakePlatform(
      fix: GeoFix(
        latitude: 31.9539,
        longitude: 35.9106,
        capturedAt: DateTime.now().toUtc(),
      ),
    );

    final fix = await DeviceLocationSource(platform: platform).current();

    expect(fix.accuracyM, isNull);
    expect(platform.fixReads, 1);
  });

  test('failures carry the kind the picker needs to recover', () async {
    final blocked = _FakePlatform(permission: LocationPermission.deniedForever);
    await expectLater(
      DeviceLocationSource(platform: blocked).current(),
      throwsA(
        isA<LocationUnavailableException>().having(
          (error) => error.kind,
          'kind',
          LocationFailureKind.permissionBlocked,
        ),
      ),
    );

    final disabled = _FakePlatform(serviceEnabled: false);
    await expectLater(
      DeviceLocationSource(platform: disabled).current(),
      throwsA(
        isA<LocationUnavailableException>().having(
          (error) => error.kind,
          'kind',
          LocationFailureKind.serviceDisabled,
        ),
      ),
    );

    final timedOut = _FakePlatform(throws: TimeoutException('no fix'));
    await expectLater(
      DeviceLocationSource(platform: timedOut).current(),
      throwsA(
        isA<LocationUnavailableException>().having(
          (error) => error.kind,
          'kind',
          LocationFailureKind.timeout,
        ),
      ),
    );
  });

  test('the platform can open the OS screens a refusal needs', () async {
    final platform = _FakePlatform(fix: _fix());
    final source = DeviceLocationSource(platform: platform);

    expect(await source.platform.openAppSettings(), isTrue);
    expect(await source.platform.openLocationSettings(), isTrue);
    expect(platform.appSettingsOpened, 1);
    expect(platform.locationSettingsOpened, 1);
  });
}
