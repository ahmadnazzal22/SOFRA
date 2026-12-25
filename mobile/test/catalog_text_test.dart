import 'package:flutter_test/flutter_test.dart';

import 'package:sofra_client/features/chat/models/catalog_search_result.dart';
import 'package:sofra_client/features/chat/models/catalog_text.dart';

CatalogSearchResult _item({
  String name = 'صنف',
  String? description,
  double price = 2.37,
}) {
  return CatalogSearchResult(
    brandId: 'brand-1',
    brandName: 'مطعم',
    branchId: 'branch-1',
    branchName: 'فرع',
    address: null,
    timezoneName: 'Asia/Amman',
    menuName: 'قائمة',
    categoryName: 'فئة',
    itemId: 'item-1',
    itemName: name,
    description: description,
    imageUrl: null,
    price: price,
    currency: 'JOD',
    isAvailable: true,
    distanceMeters: null,
  );
}

void main() {
  group('normalizeCatalogText', () {
    test('strips bold markers around an Arabic price sentence', () {
      expect(
        normalizeCatalogText('**2.37 دينار أردني**'),
        '2.37 دينار أردني',
      );
    });

    test('drops a trailing horizontal rule and joins the remaining line', () {
      expect(
        normalizeCatalogText('وجبة دجاج مشوية مع أرز\n---'),
        'وجبة دجاج مشوية مع أرز',
      );
    });

    test('removes a separator that ends a description line inline', () {
      expect(
        normalizeCatalogText(
          '60 غرام بيف، جبنة شيدر، خس، مخلل وكيتشب. ---\n**2.37 دينار أردني**',
        ),
        '60 غرام بيف، جبنة شيدر، خس، مخلل وكيتشب. 2.37 دينار أردني',
      );
    });

    test('keeps Arabic letters intact and folds Arabic-Indic digits', () {
      expect(
        normalizeCatalogText('سعر ٢٫٣٧ دينار'),
        'سعر 2٫37 دينار',
        reason: 'digits become ASCII; U+066B is a separator, not a digit',
      );
      expect(normalizeCatalogText('٢ صنف'), '2 صنف');
      expect(normalizeCatalogText('٣ أصناف'), '3 أصناف');
    });

    test('removes tatweel without changing the word', () {
      expect(normalizeCatalogText('ســـفرة'), 'سفرة');
    });

    test('cleans English markdown emphasis and code ticks', () {
      expect(
        normalizeCatalogText('**Grilled** `chicken` __plate__'),
        'Grilled chicken plate',
      );
    });

    test('preserves snake_case identifiers that only look like emphasis', () {
      expect(normalizeCatalogText('item_chicken_plate'), 'item_chicken_plate');
    });

    test('strips heading and list markers at line starts', () {
      expect(normalizeCatalogText('## العرض\n- صنف أول\n1. صنف ثانٍ'),
          'العرض صنف أول صنف ثانٍ');
    });

    test('collapses whitespace and trims', () {
      expect(normalizeCatalogText('  وجبة   دجاج  '), 'وجبة دجاج');
    });

    test('malformed content degrades to empty instead of throwing', () {
      expect(normalizeCatalogText(null), '');
      expect(normalizeCatalogText(''), '');
      expect(normalizeCatalogText('**'), '');
      expect(normalizeCatalogText('---'), '');
      expect(normalizeCatalogText('   '), '');
    });

    test('unbalanced emphasis markers are removed', () {
      expect(normalizeCatalogText('**دجاج'), 'دجاج');
      expect(normalizeCatalogText('دجاج**'), 'دجاج');
    });
  });

  group('CatalogSearchResult display values', () {
    test('keeps raw backend values while exposing cleaned display text', () {
      final item = _item(
        name: '**وجبة اطفال بيف**',
        description: '**2.37 دينار أردني**\n---',
      );

      expect(item.itemName, '**وجبة اطفال بيف**');
      expect(item.description, '**2.37 دينار أردني**\n---');
      expect(item.displayName, 'وجبة اطفال بيف');
      expect(item.displayDescription, '2.37 دينار أردني');
    });

    test('formats decimal prices with three fixed decimals', () {
      expect(_item(price: 2.37).formattedPrice, '2.370 د.أ');
      expect(_item(price: 0.5).formattedPrice, '0.500 د.أ');
      expect(_item(price: 12.345).formattedPrice, '12.345 د.أ');
    });

    test('leaves a null description as an empty display string', () {
      expect(_item().displayDescription, '');
    });
  });
}
