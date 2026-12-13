import 'catalog_search_result.dart';

class ChatEntry {
  const ChatEntry({
    required this.text,
    required this.isUser,
    this.isError = false,
    this.results = const [],
  });

  final String text;
  final bool isUser;
  final bool isError;
  final List<CatalogSearchResult> results;
}

class DraftOrderLine {
  const DraftOrderLine({required this.item, required this.quantity});

  final CatalogSearchResult item;
  final int quantity;

  DraftOrderLine withQuantity(int value) {
    return DraftOrderLine(item: item, quantity: value);
  }
}

enum DraftAddResult { added, unavailable, closedBranch, differentBranch }
