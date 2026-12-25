import 'dart:convert';

import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:sofra_client/app.dart';
import 'package:sofra_client/features/chat/data/catalog_repository.dart';
import 'package:sofra_client/features/chat/data/draft_store.dart';
import 'package:sofra_client/features/chat/data/speech_adapters.dart';
import 'package:sofra_client/features/chat/data/speech_locales.dart';
import 'package:sofra_client/features/chat/models/catalog_search_result.dart';
import 'package:sofra_client/features/chat/models/chat_entry.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';

CatalogSearchResult _item({
  String itemId = 'item-1',
  String name = 'وجبة دجاج',
  double price = 2.37,
  String branchId = 'branch-1',
}) {
  return CatalogSearchResult(
    brandId: 'brand-1',
    brandName: 'مطعم',
    branchId: branchId,
    branchName: 'فرع',
    address: null,
    timezoneName: 'Asia/Amman',
    menuName: 'قائمة',
    categoryName: 'فئة',
    itemId: itemId,
    itemName: name,
    description: null,
    imageUrl: null,
    price: price,
    currency: 'JOD',
    isAvailable: true,
    distanceMeters: null,
  );
}

class _MemoryDraftStore implements DraftStore {
  List<DraftOrderLine> saved = const [];
  int saves = 0;

  @override
  Future<List<DraftOrderLine>> load() async => saved;

  @override
  Future<void> save(List<DraftOrderLine> lines) async {
    saves++;
    saved = List.of(lines);
  }

  @override
  Future<void> clear() async => saved = const [];
}

class _FixedRepository implements CatalogRepository {
  _FixedRepository(this.results);

  final List<CatalogSearchResult> results;

  @override
  Future<List<CatalogSearchResult>> search(String query) async => results;

  @override
  void dispose() {}
}

class _OfflineRepository implements CatalogRepository {
  @override
  Future<List<CatalogSearchResult>> search(String query) async =>
      throw const CatalogApiException(CatalogApiFailure.connection);

  @override
  void dispose() {}
}

double _total(List<DraftOrderLine> lines) =>
    lines.fold(0, (sum, line) => sum + line.item.price * line.quantity);

class _SilentSpeechInput implements SpeechInputAdapter {
  @override
  Future<bool> initialize({
    required SpeechStatusHandler onStatus,
    required SpeechErrorHandler onError,
  }) async => false;

  @override
  Future<List<String>> availableLocales() async => const [];

  @override
  Future<void> listen({
    required SpeechLanguage language,
    required SpeechResultHandler onResult,
    required Duration listenFor,
    required Duration pauseFor,
  }) async {}

  @override
  Future<void> stop() async {}
}

class _SilentSpeechOutput implements SpeechOutputAdapter {
  @override
  Future<void> speak(String text, SpeechLanguage language) async {}

  @override
  Future<void> stop() async {}
}

void main() {
  group('SharedPreferencesDraftStore', () {
    setUp(() => SharedPreferences.setMockInitialValues(<String, Object>{}));

    test('round-trips a draft through a fresh store instance', () async {
      final first = SharedPreferencesDraftStore(
        await SharedPreferences.getInstance(),
      );
      await first.save([
        DraftOrderLine(item: _item(), quantity: 2),
        DraftOrderLine(item: _item(itemId: 'item-2', price: 1.5), quantity: 1),
      ]);

      // A new instance reads what the previous one wrote: this is the same
      // path the app takes after a cold start.
      final second = SharedPreferencesDraftStore(
        await SharedPreferences.getInstance(),
      );
      final restored = await second.load();

      expect(restored, hasLength(2));
      expect(restored.first.quantity, 2);
      expect(restored.first.item.itemName, 'وجبة دجاج');
      expect(_total(restored), closeTo(2.37 * 2 + 1.5, 1e-9));
    });

    test('clears the key when the draft becomes empty', () async {
      final prefs = await SharedPreferences.getInstance();
      final store = SharedPreferencesDraftStore(prefs);
      await store.save([DraftOrderLine(item: _item(), quantity: 1)]);
      expect(prefs.getString(SharedPreferencesDraftStore.storageKey), isNotNull);

      await store.save(const []);

      expect(prefs.getString(SharedPreferencesDraftStore.storageKey), isNull);
      expect(await store.load(), isEmpty);
    });

    test('discards truncated JSON instead of throwing', () async {
      SharedPreferences.setMockInitialValues(<String, Object>{
        SharedPreferencesDraftStore.storageKey: '{"version":1,"lines":[',
      });
      final store = SharedPreferencesDraftStore(
        await SharedPreferences.getInstance(),
      );

      expect(await store.load(), isEmpty);
    });

    test('discards a payload from an older schema', () async {
      SharedPreferences.setMockInitialValues(<String, Object>{
        SharedPreferencesDraftStore.storageKey:
            jsonEncode({'version': 0, 'lines': []}),
      });
      final store = SharedPreferencesDraftStore(
        await SharedPreferences.getInstance(),
      );

      expect(await store.load(), isEmpty);
    });

    test('keeps valid lines and drops a corrupt one', () async {
      final valid = _item(itemId: 'item-ok');
      SharedPreferences.setMockInitialValues(<String, Object>{
        SharedPreferencesDraftStore.storageKey: jsonEncode({
          'version': 1,
          'lines': [
            {'quantity': 2, 'item': valid.toJson()},
            {
              'quantity': 1,
              'item': {...valid.toJson(), 'price': 0},
            },
            {'quantity': 0, 'item': valid.toJson()},
            {'quantity': 1, 'item': 'not-a-map'},
          ],
        }),
      });
      final store = SharedPreferencesDraftStore(
        await SharedPreferences.getInstance(),
      );

      final restored = await store.load();

      expect(restored, hasLength(1));
      expect(restored.single.item.itemId, 'item-ok');
      expect(restored.single.quantity, 2);
    });
  });

  group('draft recovery', () {
    test('a new view model restores quantities and recomputes the subtotal',
        () async {
      final store = _MemoryDraftStore();
      final first = ChatViewModel(_FixedRepository(const []), store: store);
      first.addToDraft(_item());
      first.addToDraft(_item());
      first.addToDraft(_item(itemId: 'item-2', price: 1.5));
      first.changeDraftQuantity('item-1', 1);

      expect(first.draftLines, hasLength(2));
      expect(first.quantityFor('item-1'), 3);

      final restarted = ChatViewModel(_FixedRepository(const []), store: store);
      await restarted.restoreDraft();

      expect(restarted.draftLines, hasLength(2));
      expect(restarted.quantityFor('item-1'), 3);
      expect(restarted.quantityFor('item-2'), 1);
      expect(_total(restarted.draftLines), closeTo(2.37 * 3 + 1.5, 1e-9));
      expect(restarted.hasDraft, isTrue);
    });

    test('persists the draft after quantity changes and removals', () async {
      final store = _MemoryDraftStore();
      final viewModel = ChatViewModel(_FixedRepository(const []), store: store);
      viewModel.addToDraft(_item());
      viewModel.changeDraftQuantity('item-1', 1);
      expect(store.saved.single.quantity, 2);

      viewModel.changeDraftQuantity('item-1', -2);

      expect(store.saved, isEmpty);
      expect(viewModel.draftLines, isEmpty);
    });

    test('recovers the draft even when the backend is unreachable', () async {
      final store = _MemoryDraftStore()
        ..saved = [DraftOrderLine(item: _item(), quantity: 2)];
      final viewModel = ChatViewModel(_OfflineRepository(), store: store);

      await viewModel.restoreDraft();

      expect(viewModel.quantityFor('item-1'), 2);
      expect(viewModel.entries.single.isError, isFalse);
    });

    test('a user selection made before recovery wins over stored lines',
        () async {
      final store = _MemoryDraftStore()
        ..saved = [DraftOrderLine(item: _item(itemId: 'old'), quantity: 5)];
      final viewModel = ChatViewModel(_FixedRepository(const []), store: store);

      viewModel.addToDraft(_item(itemId: 'new'));
      await viewModel.restoreDraft();

      expect(viewModel.draftLines.single.item.itemId, 'new');
      expect(viewModel.quantityFor('old'), 0);
    });

    test('ignores a stored draft that mixes branches', () async {
      final store = _MemoryDraftStore()
        ..saved = [
          DraftOrderLine(item: _item(branchId: 'branch-1'), quantity: 1),
          DraftOrderLine(
            item: _item(itemId: 'item-2', branchId: 'branch-2'),
            quantity: 1,
          ),
        ];
      final viewModel = ChatViewModel(_FixedRepository(const []), store: store);

      await viewModel.restoreDraft();

      expect(viewModel.draftLines, isEmpty);
    });
  });

  group('app restart', () {
    testWidgets('a fresh app instance shows the recovered draft', (
      WidgetTester tester,
    ) async {
      final store = _MemoryDraftStore();
      final results = [_item(), _item(itemId: 'item-2', price: 1.5)];

      await tester.pumpWidget(
        SofraApp(
          repository: _FixedRepository(results),
          draftStore: store,
          speechInput: _SilentSpeechInput(),
          speechOutput: _SilentSpeechOutput(),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('وجبة مشبعة'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('أضف').hitTestable().first);
      await tester.pumpAndSettle();
      expect(store.saved, hasLength(1));

      // Tear the first app down completely, then build a new one over the same
      // durable store: this is the widget-level equivalent of a cold start.
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();

      await tester.pumpWidget(
        SofraApp(
          repository: _FixedRepository(const []),
          draftStore: store,
          speechInput: _SilentSpeechInput(),
          speechOutput: _SilentSpeechOutput(),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byTooltip('مسودة الطلب'), findsOneWidget);
      await tester.tap(find.byTooltip('مسودة الطلب'));
      await tester.pumpAndSettle();

      expect(find.text('لم تضف أصنافاً إلى المسودة بعد.'), findsNothing);
      expect(find.text('وجبة دجاج'), findsWidgets);
      expect(find.textContaining('2.370'), findsWidgets);
    });
  });
}
