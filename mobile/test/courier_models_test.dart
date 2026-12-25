import 'package:flutter_test/flutter_test.dart';

import 'package:sofra_client/features/courier/models/courier_models.dart';

Map<String, dynamic> _payload({
  String status = 'assigned',
  Object? total = '12.500',
  Object? location,
  Object? courier = const {
    'display_name': 'Sami',
    'phone_e164': '+962790000001',
  },
  String? note = 'Ring twice',
}) {
  return {
    'id': '11111111-1111-1111-1111-111111111111',
    'order_id': '22222222-2222-2222-2222-222222222222',
    'store_id': '33333333-3333-3333-3333-333333333333',
    'branch_id': '44444444-4444-4444-4444-444444444444',
    'status': status,
    'version': 3,
    'order_status': 'ready',
    'total': total,
    'currency': 'JOD',
    'delivery_address': 'Al Zarqa, 12 Omar St',
    'customer_note': note,
    'courier': courier,
    'location': location,
    'location_is_stale': false,
    'assigned_at': '2026-11-19T10:00:00+00:00',
    'picked_up_at': null,
    'delivered_at': null,
    'failed_at': null,
    'failure_reason': null,
  };
}

void main() {
  group('CourierDelivery.fromJson', () {
    test('parses the backend contract', () {
      final delivery = CourierDelivery.fromJson(_payload());

      expect(delivery.status, DeliveryStatus.assigned);
      expect(delivery.version, 3);
      expect(delivery.total, '12.500');
      expect(delivery.currency, 'JOD');
      expect(delivery.deliveryAddress, 'Al Zarqa, 12 Omar St');
      expect(delivery.customerNote, 'Ring twice');
      expect(delivery.courierName, 'Sami');
      expect(delivery.assignedAt?.isUtc, isTrue);
    });

    test('accepts a numeric total without losing the decimal', () {
      expect(CourierDelivery.fromJson(_payload(total: 12.5)).total, '12.5');
    });

    test('parses a location block', () {
      final delivery = CourierDelivery.fromJson(
        _payload(
          location: {
            'latitude': '32.0728',
            'longitude': '36.0876',
            'recorded_at': '2026-11-19T10:05:00Z',
            'accuracy_m': '8.5',
          },
        ),
      );

      expect(delivery.location, isNotNull);
      expect(delivery.location!.latitude, closeTo(32.0728, 1e-9));
      expect(delivery.location!.accuracyM, closeTo(8.5, 1e-9));
    });

    test('rejects an unknown status instead of guessing', () {
      expect(
        () => CourierDelivery.fromJson(_payload(status: 'teleported')),
        throwsFormatException,
      );
    });

    test('rejects a payload missing the delivery address', () {
      final payload = _payload()..remove('delivery_address');
      expect(() => CourierDelivery.fromJson(payload), throwsFormatException);
    });

    test('tolerates a null courier block', () {
      final delivery = CourierDelivery.fromJson(_payload(courier: null));
      expect(delivery.courierName, isNull);
      expect(delivery.courierPhone, isNull);
    });
  });

  group('lifecycle', () {
    test('follows the server transition map exactly', () {
      expect(DeliveryStatus.assigned.next, DeliveryStatus.headingToRestaurant);
      expect(
        DeliveryStatus.headingToRestaurant.next,
        DeliveryStatus.pickedUp,
      );
      expect(DeliveryStatus.pickedUp.next, DeliveryStatus.headingToCustomer);
      expect(DeliveryStatus.headingToCustomer.next, DeliveryStatus.delivered);
      expect(DeliveryStatus.delivered.next, isNull);
      expect(DeliveryStatus.failed.next, isNull);
      expect(DeliveryStatus.awaitingCourier.next, isNull);
    });

    test('marks in-progress and terminal states', () {
      expect(DeliveryStatus.assigned.isActive, isTrue);
      expect(DeliveryStatus.pickedUp.isActive, isTrue);
      expect(DeliveryStatus.delivered.isActive, isFalse);
      expect(DeliveryStatus.delivered.isTerminal, isTrue);
      expect(DeliveryStatus.awaitingCourier.isActive, isFalse);
      expect(DeliveryStatus.awaitingCourier.isTerminal, isFalse);
    });
  });
}
