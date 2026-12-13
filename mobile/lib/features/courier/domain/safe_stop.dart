import 'dart:math' as math;

import '../../checkout/data/location_source.dart';

/// How much the client can honestly say about the vehicle being stopped.
///
/// This is device evidence only. The server never validates a speed, so the
/// interface must never present these values as a verified safety guarantee.
enum SafeStopStatus {
  /// No reading has been observed yet.
  unknown,

  /// Readings exist but cannot confirm a stop (weak accuracy, stale fix, no
  /// speed, or too short a window). The action stays unavailable.
  insufficient,

  /// Movement was detected in the latest accepted reading.
  moving,

  /// Three or more valid consecutive readings over at least five seconds all
  /// report a speed at or below the threshold.
  stopped,
}

class SafeStopEvidence {
  const SafeStopEvidence({
    required this.status,
    this.speedMps,
    this.accuracyM,
    this.readingAge,
    this.stableReadings = 0,
    this.reason,
    this.window,
  });

  final SafeStopStatus status;

  /// The speed used for the decision (device speed or displacement-derived).
  final double? speedMps;
  final double? accuracyM;

  /// Age of the reading the decision is based on.
  final Duration? readingAge;

  /// How many consecutive valid readings support this assessment.
  final int stableReadings;

  /// Time actually spanned by those readings.
  final Duration? window;

  /// Arabic explanation, shown whenever [status] is not [SafeStopStatus.stopped].
  final String? reason;

  bool get allowsFinalAction => status == SafeStopStatus.stopped;
  bool get isMoving => status == SafeStopStatus.moving;

  String get label => switch (status) {
    SafeStopStatus.stopped => 'متوقف — التأكيد متاح',
    SafeStopStatus.moving => 'المركبة تتحرك — التأكيد معطّل',
    SafeStopStatus.insufficient => 'تحقّق التوقف غير متاح',
    SafeStopStatus.unknown => 'بانتظار قراءة موقع',
  };

  /// Speed rounded for display; null when no trustworthy speed exists.
  int? get speedKmh {
    final speed = speedMps;
    if (speed == null) return null;
    return (speed * 3.6).round();
  }

  SafeStopEvidence copyWith({
    SafeStopStatus? status,
    double? speedMps,
    double? accuracyM,
    Duration? readingAge,
    int? stableReadings,
    String? reason,
    Duration? window,
  }) => SafeStopEvidence(
    status: status ?? this.status,
    speedMps: speedMps ?? this.speedMps,
    accuracyM: accuracyM ?? this.accuracyM,
    readingAge: readingAge ?? this.readingAge,
    stableReadings: stableReadings ?? this.stableReadings,
    reason: reason ?? this.reason,
    window: window ?? this.window,
  );
}

const SafeStopEvidence safeStopUnknown = SafeStopEvidence(
  status: SafeStopStatus.unknown,
);

class _Sample {
  const _Sample({
    required this.at,
    required this.latitude,
    required this.longitude,
    required this.speedMps,
    required this.accuracyM,
  });

  final DateTime at;
  final double latitude;
  final double longitude;
  final double speedMps;
  final double accuracyM;
}

/// Turns a sequence of raw device fixes into [SafeStopEvidence].
///
/// A fix counts only when every one of these holds:
/// * usable coordinates and a captured timestamp,
/// * horizontal accuracy at or below [minAccuracyM],
/// * a speed at or below [maxSpeedMps] from the device, or derived from the
///   displacement since the previous accepted fix when the device has none,
/// * the reading itself is no older than [maxReadingAge].
///
/// A stop is confirmed only after [requiredReadings] consecutive such readings
/// spanning at least [requiredWindow]. Any moving, weak or stale reading clears
/// the streak, so a single good sample can never unlock a delivery action.
class SafeStopTracker {
  SafeStopTracker({
    this.minAccuracyM = 30,
    this.maxSpeedMps = 1.5,
    this.maxSpeedAccuracyMps = 5,
    this.maxReadingAge = const Duration(seconds: 10),
    this.requiredReadings = 3,
    this.requiredWindow = const Duration(seconds: 5),
    this.maxDerivedGap = const Duration(seconds: 15),
    this.maxFutureSkew = const Duration(seconds: 5),
  });

  /// Horizontal accuracy above this makes a zero speed meaningless: the device
  /// may simply not know where it is.
  final double minAccuracyM;

  /// ~5.4 km/h. Above this the vehicle is treated as moving.
  final double maxSpeedMps;

  /// A device speed whose own accuracy is worse than this is ignored, and the
  /// displacement fallback is used instead.
  final double maxSpeedAccuracyMps;

  final Duration maxReadingAge;
  final int requiredReadings;
  final Duration requiredWindow;
  final Duration maxDerivedGap;

  /// A fix stamped further in the future than this is a clock problem, not a
  /// position.
  final Duration maxFutureSkew;

  final List<_Sample> _samples = <_Sample>[];

  /// Last accurate, fresh reading, kept even when the device reported no speed:
  /// the next fix derives its speed from this displacement.
  _Sample? _lastSample;

  SafeStopEvidence _current = safeStopUnknown;

  SafeStopEvidence get current => _current;

  /// Feeds one fix. [now] is the device clock at the moment of observation.
  SafeStopEvidence add(GeoFix fix, {required DateTime now}) {
    if (!fix.isUsable) {
      return _reject('قراءة الموقع غير صالحة.');
    }
    final capturedAt = fix.capturedAt;
    if (capturedAt == null) {
      return _reject('الجهاز لم يوفّر وقت قراءة الموقع.');
    }
    final observedAt = now.toUtc();
    final stamp = capturedAt.toUtc();
    final rawAge = observedAt.difference(stamp);
    if (rawAge < Duration.zero && rawAge.abs() > maxFutureSkew) {
      return _reject('وقت قراءة الموقع متقدّم على ساعة الجهاز.');
    }
    final age = rawAge.isNegative ? Duration.zero : rawAge;
    if (age > maxReadingAge) {
      return _reject('آخر قراءة عمرها ${age.inSeconds} ثانية.');
    }
    final accuracy = fix.accuracyM;
    if (accuracy == null) {
      return _reject('الجهاز لم يوفّر دقة للموقع.');
    }
    if (accuracy > minAccuracyM) {
      return _reject('دقة الموقع ضعيفة (${accuracy.round()} م).');
    }
    final speed = _speedFor(fix, stamp);
    final sample = _Sample(
      at: stamp,
      latitude: fix.latitude,
      longitude: fix.longitude,
      speedMps: speed ?? 0,
      accuracyM: accuracy,
    );
    _lastSample = sample;
    if (speed == null) {
      _samples.clear();
      return _emit(
        SafeStopEvidence(
          status: SafeStopStatus.insufficient,
          accuracyM: accuracy,
          readingAge: age,
          reason: 'السرعة غير متاحة من الجهاز.',
        ),
      );
    }
    if (speed > maxSpeedMps) {
      _samples.clear();
      return _emit(
        SafeStopEvidence(
          status: SafeStopStatus.moving,
          speedMps: speed,
          accuracyM: accuracy,
          readingAge: age,
          reason: 'المركبة تتحرك الآن (${(speed * 3.6).round()} كم/س).',
        ),
      );
    }

    _samples.add(sample);
    if (_samples.length > requiredReadings * 3) {
      _samples.removeAt(0);
    }

    final window = _samples.last.at.difference(_samples.first.at);
    if (_samples.length >= requiredReadings && window >= requiredWindow) {
      return _emit(
        SafeStopEvidence(
          status: SafeStopStatus.stopped,
          speedMps: speed,
          accuracyM: accuracy,
          readingAge: age,
          stableReadings: _samples.length,
          window: window,
        ),
      );
    }
    return _emit(
      SafeStopEvidence(
        status: SafeStopStatus.insufficient,
        speedMps: speed,
        accuracyM: accuracy,
        readingAge: age,
        stableReadings: _samples.length,
        window: window.isNegative ? Duration.zero : window,
        reason:
            'جارٍ تأكيد التوقف (${_samples.length}/$requiredReadings قراءات، '
            '${window.inSeconds} من $requiredWindow.inSeconds ث).',
      ),
    );
  }

  /// Drops every observation, e.g. when a trip or an evidence session ends.
  void reset() {
    _samples.clear();
    _lastSample = null;
    _current = safeStopUnknown;
  }

  double? _speedFor(GeoFix fix, DateTime stamp) {
    final reported = fix.speedMps;
    final reportedAccuracy = fix.speedAccuracyMps;
    if (reported != null &&
        reported.isFinite &&
        reported >= 0 &&
        (reportedAccuracy == null ||
            (reportedAccuracy.isFinite &&
                reportedAccuracy <= maxSpeedAccuracyMps))) {
      return reported;
    }
    final previous = _lastSample;
    if (previous == null) return null;
    final gap = stamp.difference(previous.at);
    if (gap <= Duration.zero || gap > maxDerivedGap) return null;
    final metres = _distanceM(
      previous.latitude,
      previous.longitude,
      fix.latitude,
      fix.longitude,
    );
    return metres / gap.inMilliseconds * 1000;
  }

  SafeStopEvidence _reject(String reason) {
    _samples.clear();
    _lastSample = null;
    return _emit(
      SafeStopEvidence(
        status: SafeStopStatus.insufficient,
        reason: reason,
      ),
    );
  }

  SafeStopEvidence _emit(SafeStopEvidence evidence) {
    _current = evidence;
    return evidence;
  }
}

/// Great-circle distance in metres on the mean Earth sphere (same radius the
/// server uses for its tracked segments).
double _distanceM(
  double latitude1,
  double longitude1,
  double latitude2,
  double longitude2,
) {
  const earthRadiusM = 6371008.8;
  final phi1 = latitude1 * math.pi / 180;
  final phi2 = latitude2 * math.pi / 180;
  final deltaPhi = phi2 - phi1;
  final deltaLambda = (longitude2 - longitude1) * math.pi / 180;
  final haversine =
      math.sin(deltaPhi / 2) * math.sin(deltaPhi / 2) +
      math.cos(phi1) *
          math.cos(phi2) *
          math.sin(deltaLambda / 2) *
          math.sin(deltaLambda / 2);
  final angle = 2 * math.asin(math.min(1.0, math.sqrt(haversine)));
  return earthRadiusM * angle;
}
