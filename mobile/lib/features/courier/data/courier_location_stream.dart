import 'package:geolocator/geolocator.dart';

import '../../checkout/data/location_source.dart';

/// A stream of the courier's own fixes while the driver screen is open.
///
/// Foreground only by design: the stream lives as long as the screen keeps it
/// open, so the app never tracks a position in the background (no foreground
/// service, no wake lock, nothing hidden from the courier).
abstract interface class CourierLocationStream {
  Stream<GeoFix> positions();
}

class DeviceCourierLocationStream implements CourierLocationStream {
  const DeviceCourierLocationStream({this.distanceFilterM = 0});

  /// No distance filter: a parked courier must keep receiving (identical)
  /// positions, otherwise the client can never observe that the vehicle stopped.
  /// The reporting throttle lives in the view model (`minReportInterval`), so a
  /// stationary stream does not turn into a stream of requests.
  final int distanceFilterM;

  @override
  Stream<GeoFix> positions() => Geolocator.getPositionStream(
    locationSettings: LocationSettings(
      accuracy: LocationAccuracy.high,
      distanceFilter: distanceFilterM,
    ),
  ).map(
    (position) => GeoFix(
      latitude: position.latitude,
      longitude: position.longitude,
      accuracyM: position.accuracy,
      capturedAt: position.timestamp.toUtc(),
      speedMps: position.speed,
      speedAccuracyMps: position.speedAccuracy,
    ),
  );
}
