import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';
import 'package:sofra_client/features/courier/domain/safe_stop.dart';

final DateTime _t0 = DateTime.utc(2026, 11, 25, 10);

GeoFix _fix({
  required DateTime at,
  double speed = 0,
  double? accuracy = 6,
  double latitude = 32.0700,
  double longitude = 36.0800,
  bool speedUnavailable = false,
}) => GeoFix(
  latitude: latitude,
  longitude: longitude,
  accuracyM: accuracy,
  capturedAt: at,
  speedMps: speedUnavailable ? null : speed,
  speedAccuracyMps: speedUnavailable ? null : 0.4,
);

void main() {
  test('three valid stationary readings over five seconds confirm a stop', () {
    final tracker = SafeStopTracker();
    tracker.add(_fix(at: _t0), now: _t0);
    tracker.add(_fix(at: _t0.add(const Duration(seconds: 3))), now: _t0.add(const Duration(seconds: 3)));
    final evidence = tracker.add(
      _fix(at: _t0.add(const Duration(seconds: 6))),
      now: _t0.add(const Duration(seconds: 6)),
    );

    expect(evidence.status, SafeStopStatus.stopped);
    expect(evidence.allowsFinalAction, isTrue);
    expect(evidence.stableReadings, 3);
    expect(evidence.window, const Duration(seconds: 6));
  });

  test('two readings are never enough, however long they span', () {
    final tracker = SafeStopTracker();
    tracker.add(_fix(at: _t0), now: _t0);
    final evidence = tracker.add(
      _fix(at: _t0.add(const Duration(seconds: 20))),
      now: _t0.add(const Duration(seconds: 20)),
    );

    expect(evidence.status, SafeStopStatus.insufficient);
    expect(evidence.reason, contains('2/3'));
  });

  test('readings closer than five seconds do not confirm a stop', () {
    final tracker = SafeStopTracker();
    tracker.add(_fix(at: _t0), now: _t0);
    tracker.add(_fix(at: _t0.add(const Duration(seconds: 1))), now: _t0.add(const Duration(seconds: 1)));
    final evidence = tracker.add(
      _fix(at: _t0.add(const Duration(seconds: 2))),
      now: _t0.add(const Duration(seconds: 2)),
    );

    expect(evidence.status, SafeStopStatus.insufficient);
    expect(evidence.stableReadings, 3);
  });

  test('movement is detected and clears the streak', () {
    final tracker = SafeStopTracker();
    tracker.add(_fix(at: _t0), now: _t0);
    tracker.add(_fix(at: _t0.add(const Duration(seconds: 3))), now: _t0.add(const Duration(seconds: 3)));
    final moving = tracker.add(
      _fix(at: _t0.add(const Duration(seconds: 6)), speed: 8),
      now: _t0.add(const Duration(seconds: 6)),
    );

    expect(moving.status, SafeStopStatus.moving);
    expect(moving.isMoving, isTrue);
    expect(moving.reason, contains('تتحرك'));

    final afterStop = tracker.add(
      _fix(at: _t0.add(const Duration(seconds: 9))),
      now: _t0.add(const Duration(seconds: 9)),
    );
    expect(afterStop.status, SafeStopStatus.insufficient, reason: 'streak restarted');
    expect(afterStop.stableReadings, 1);
  });

  test('weak accuracy is never presented as a confirmed stop', () {
    final tracker = SafeStopTracker();
    final evidence = tracker.add(
      _fix(at: _t0, accuracy: 85),
      now: _t0,
    );

    expect(evidence.status, SafeStopStatus.insufficient);
    expect(evidence.reason, contains('85'));
    expect(evidence.allowsFinalAction, isFalse);
  });

  test('a stale reading is rejected with its age', () {
    final tracker = SafeStopTracker();
    final evidence = tracker.add(
      _fix(at: _t0),
      now: _t0.add(const Duration(seconds: 25)),
    );

    expect(evidence.status, SafeStopStatus.insufficient);
    expect(evidence.reason, contains('25'));
    expect(evidence.readingAge, isNull);
  });

  test('a device without speed cannot confirm a stop on the first reading', () {
    final tracker = SafeStopTracker();
    final evidence = tracker.add(
      _fix(at: _t0, speedUnavailable: true),
      now: _t0,
    );

    expect(evidence.status, SafeStopStatus.insufficient);
    expect(evidence.reason, contains('السرعة'));
    expect(evidence.speedMps, isNull);
  });

  test('displacement supplies the speed when the device reports none', () {
    final tracker = SafeStopTracker();
    // The first fix cannot supply a speed, so it is rejected; the following
    // fixes derive ~0.44 m/s from ~1.1 m per 2.5 s.
    SafeStopEvidence evidence = tracker.add(
      _fix(at: _t0, speedUnavailable: true, latitude: 32.07000),
      now: _t0,
    );
    expect(evidence.reason, contains('السرعة'));

    for (var i = 1; i <= 3; i++) {
      final at = _t0.add(Duration(milliseconds: 2500 * i));
      evidence = tracker.add(
        _fix(
          at: at,
          speedUnavailable: true,
          latitude: 32.07000 + 0.00001 * i,
        ),
        now: at,
      );
    }

    expect(evidence.status, SafeStopStatus.stopped);
    expect(evidence.speedMps, isNotNull);
    expect(evidence.speedMps! < 1.5, isTrue);
    expect(evidence.stableReadings, 3);
  });

  test('an unreliable speed accuracy falls back to displacement', () {
    final tracker = SafeStopTracker();
    final first = tracker.add(
      GeoFix(
        latitude: 32.07000,
        longitude: 36.0800,
        accuracyM: 5,
        capturedAt: _t0,
        speedMps: 0,
        speedAccuracyMps: 40,
      ),
      now: _t0,
    );

    expect(first.status, SafeStopStatus.insufficient);
    expect(first.reason, contains('السرعة'));
  });

  test('a fix from the future is rejected as a clock problem', () {
    final tracker = SafeStopTracker();
    final evidence = tracker.add(
      _fix(at: _t0.add(const Duration(minutes: 2))),
      now: _t0,
    );

    expect(evidence.status, SafeStopStatus.insufficient);
    expect(evidence.reason, contains('متقدّم'));
  });

  test('reset forgets everything', () {
    final tracker = SafeStopTracker();
    tracker.add(_fix(at: _t0), now: _t0);
    tracker.reset();

    expect(tracker.current.status, SafeStopStatus.unknown);
  });
}
