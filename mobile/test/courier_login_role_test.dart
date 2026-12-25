import 'package:flutter_test/flutter_test.dart';

import 'package:sofra_client/features/auth/presentation/login_screen.dart';

void main() {
  group('homeRouteForRole', () {
    test('a courier lands on the delivery dashboard', () {
      expect(homeRouteForRole('courier'), '/courier');
    });

    test('a customer lands on the assistant chat', () {
      expect(homeRouteForRole('customer'), '/chat');
    });

    test('an absent role falls back to the customer home', () {
      expect(homeRouteForRole(null), '/chat');
    });

    test('an unrelated staff role does not gain the courier surface', () {
      expect(homeRouteForRole('admin'), '/chat');
      expect(homeRouteForRole('store_owner'), '/chat');
    });
  });
}
