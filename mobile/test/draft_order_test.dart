import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/chat/data/catalog_repository.dart';
import 'package:sofra_client/features/chat/models/catalog_search_result.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';

const _item = CatalogSearchResult(
  brandId: 'brand-1',
  brandName: 'برجر ميكرز',
  branchId: 'branch-1',
  branchName: 'فرع تجريبي 1',
  address: 'عمّان',
  timezoneName: 'Asia/Amman',
  menuName: 'القائمة الرئيسية',
  categoryName: 'وجبات',
  itemId: 'item-1',
  itemName: 'وجبة مشبعة',
  description: 'وصف',
  imageUrl: null,
  price: 2.5,
  currency: 'JOD',
  isAvailable: true,
  distanceMeters: 800,
);

void main() {
  testWidgets('draft sheet opens above the chat route provider scope', (
    WidgetTester tester,
  ) async {
    final repository = _FakeCatalogRepository(results: [_item]);
    await tester.pumpWidget(SofraApp(repository: repository));
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField), 'وجبة');
    await tester.tap(find.byTooltip('إرسال الطلب'));
    await tester.pumpAndSettle();

    await tester.tap(find.widgetWithText(FilledButton, 'أضف').first);
    await tester.pumpAndSettle();

    // Opening the sheet used to throw ProviderNotFoundException because the
    // modal route is built by the app-level Navigator, above the /chat route.
    await tester.tap(find.byTooltip('مسودة الطلب'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    expect(find.text('مسودة طلبك'), findsOneWidget);
    expect(find.text('2.500 د.أ'), findsWidgets);

    await tester.tap(find.byTooltip('زيادة الكمية'));
    await tester.pumpAndSettle();
    expect(find.text('2'), findsOneWidget);
    expect(find.text('5.000 د.أ'), findsOneWidget);

    await tester.tap(find.byTooltip('تقليل الكمية'));
    await tester.pumpAndSettle();
    expect(find.text('2.500 د.أ'), findsWidgets);
    expect(tester.takeException(), isNull);

    // Closing and reopening the sheet keeps the same view model and draft.
    await tester.tapAt(const Offset(400, 80));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('مسودة الطلب'));
    await tester.pumpAndSettle();
    expect(find.text('مسودة طلبك'), findsOneWidget);
    expect(find.text('2.500 د.أ'), findsWidgets);
  });

  test('disposing the chat view model does not close the shared repository', () {
    final repository = _FakeCatalogRepository(results: const []);
    final viewModel = ChatViewModel(repository);

    viewModel.dispose();

    expect(repository.disposeCount, 0);
  });
}

class _FakeCatalogRepository implements CatalogRepository {
  _FakeCatalogRepository({required this.results});

  final List<CatalogSearchResult> results;
  int disposeCount = 0;

  @override
  Future<List<CatalogSearchResult>> search(String query) async => results;

  @override
  void dispose() {
    disposeCount++;
  }
}
