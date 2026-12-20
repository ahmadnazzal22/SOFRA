import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';

/// The customer's map refresh rate is a load decision as much as a UX one, so
/// the default values are pinned here.
void main() {
  test('polling is fast only while the courier is on the way', () {
    expect(
      trackingPollDelay(orderStatus: 'out_for_delivery'),
      const Duration(seconds: 5),
    );

    for (final status in ['pending', 'accepted', 'preparing', 'ready', null]) {
      expect(
        trackingPollDelay(orderStatus: status),
        const Duration(seconds: 15),
        reason: 'status $status does not need a 5-second refresh',
      );
    }
  });

  test('a failure backs off exponentially and never exceeds 30 seconds', () {
    expect(trackingPollDelay(failures: 1), const Duration(seconds: 10));
    expect(trackingPollDelay(failures: 2), const Duration(seconds: 20));
    expect(trackingPollDelay(failures: 3), const Duration(seconds: 30));
    expect(trackingPollDelay(failures: 12), const Duration(seconds: 30));
    expect(
      trackingPollDelay(failures: 2, orderStatus: 'out_for_delivery'),
      const Duration(seconds: 20),
      reason: 'a failing network backs off even during the delivery leg',
    );
  });

  test('the fastest refresh stays at 12 requests per minute per screen', () {
    const fastest = Duration(seconds: 5);
    expect(
      trackingPollDelay(orderStatus: 'out_for_delivery').inSeconds,
      greaterThanOrEqualTo(fastest.inSeconds),
    );
    expect(Duration(seconds: 60).inSeconds ~/ fastest.inSeconds, 12);
  });
}
