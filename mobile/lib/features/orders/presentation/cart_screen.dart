import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../../auth/data/auth_session.dart';
import '../../chat/data/draft_store.dart';
import '../../chat/models/chat_entry.dart';
import '../models/order_models.dart';

/// The customer's editable cart. It is the same durable draft the chat writes,
/// so adding a dish in chat and opening the cart never diverge.
class CartScreen extends StatefulWidget {
  const CartScreen({super.key});

  @override
  State<CartScreen> createState() => _CartScreenState();
}

class _CartScreenState extends State<CartScreen> {
  bool _loading = true;
  List<DraftOrderLine> _lines = const [];

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final lines = await context.read<DraftStore>().load();
      if (!mounted) return;
      setState(() {
        _lines = lines;
        _loading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _loading = false);
    }
  }

  Future<void> _update(String itemId, int change) async {
    DraftOrderLine? current;
    for (final line in _lines) {
      if (line.item.itemId == itemId) {
        current = line;
        break;
      }
    }
    if (current == null) return;
    final quantity = current.quantity + change;
    final updated = quantity <= 0
        ? _lines.where((line) => line.item.itemId != itemId).toList()
        : [
            for (final line in _lines)
              if (line.item.itemId == itemId) line.withQuantity(quantity) else line,
          ];
    setState(() => _lines = updated);
    await context.read<DraftStore>().save(updated);
  }

  Future<void> _clear() async {
    setState(() => _lines = const []);
    await context.read<DraftStore>().clear();
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    final signedIn = context.watch<AuthSession>().isSignedIn;
    final total = _lines.fold<double>(
      0,
      (sum, line) => sum + line.item.price * line.quantity,
    );
    final currency = _lines.isEmpty ? 'JOD' : _lines.first.item.currency;

    return Scaffold(
      appBar: AppBar(
        title: Text(l10n.cartTitle),
        actions: [
          if (_lines.isNotEmpty)
            TextButton(
              onPressed: _clear,
              child: Text(l10n.cartClear),
            ),
        ],
      ),
      body: Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [SofraColors.cream, SofraColors.surface],
          ),
        ),
        child: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 720),
              child: _loading
                  ? const Center(child: CircularProgressIndicator())
                  : _lines.isEmpty
                      ? _EmptyCart(l10n: l10n)
                      : ListView(
                          padding: const EdgeInsets.fromLTRB(20, 20, 20, 28),
                          children: [
                            Text(
                              _lines.first.item.branchName,
                              style: Theme.of(context).textTheme.titleLarge,
                            ),
                            const SizedBox(height: 4),
                            Text(
                              l10n.cartReviewHint,
                              style: const TextStyle(color: SofraColors.muted),
                            ),
                            const SizedBox(height: 18),
                            Container(
                              decoration: SofraDecorations.warmCard,
                              child: Column(
                                children: [
                                  for (var index = 0;
                                      index < _lines.length;
                                      index++) ...[
                                    _CartLineTile(
                                      line: _lines[index],
                                      onDecrease: () => _update(
                                        _lines[index].item.itemId,
                                        -1,
                                      ),
                                      onIncrease: () => _update(
                                        _lines[index].item.itemId,
                                        1,
                                      ),
                                    ),
                                    if (index != _lines.length - 1)
                                      const Divider(height: 1),
                                  ],
                                ],
                              ),
                            ),
                            const SizedBox(height: 18),
                            Container(
                              padding: const EdgeInsets.all(18),
                              decoration: SofraDecorations.warmCard,
                              child: Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      l10n.totalLabel,
                                      style: const TextStyle(
                                        fontWeight: FontWeight.w800,
                                        fontSize: 16,
                                      ),
                                    ),
                                  ),
                                  Text(
                                    formatMoney(total.toStringAsFixed(3), currency),
                                    style: const TextStyle(
                                      color: SofraColors.forest,
                                      fontWeight: FontWeight.w900,
                                      fontSize: 20,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            const SizedBox(height: 22),
                            if (!signedIn) ...[
                              _SignInNotice(text: l10n.loginRequiredForOrders),
                              const SizedBox(height: 12),
                            ],
                            FilledButton(
                              onPressed: signedIn
                                  ? () => context.push('/checkout', extra: _lines)
                                  : () => context.push('/login'),
                              style: FilledButton.styleFrom(
                                minimumSize: const Size.fromHeight(54),
                              ),
                              child: Text(l10n.continueToCheckout),
                            ),
                          ],
                        ),
            ),
          ),
        ),
      ),
    );
  }
}

class _CartLineTile extends StatelessWidget {
  const _CartLineTile({
    required this.line,
    required this.onDecrease,
    required this.onIncrease,
  });

  final DraftOrderLine line;
  final VoidCallback onDecrease;
  final VoidCallback onIncrease;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  line.item.displayName,
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 3),
                Text(
                  formatMoney(
                    (line.item.price * line.quantity).toStringAsFixed(3),
                    line.item.currency,
                  ),
                  style: const TextStyle(
                    color: SofraColors.muted,
                    fontSize: 12,
                  ),
                ),
              ],
            ),
          ),
          IconButton(
            tooltip: '−',
            onPressed: onDecrease,
            icon: const Icon(Icons.remove_circle_outline),
          ),
          Text(
            '${line.quantity}',
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
          IconButton(
            tooltip: '+',
            onPressed: onIncrease,
            icon: const Icon(Icons.add_circle_outline),
          ),
        ],
      ),
    );
  }
}

class _EmptyCart extends StatelessWidget {
  const _EmptyCart({required this.l10n});

  final AppLocalizations l10n;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(32),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(
              Icons.shopping_bag_outlined,
              size: 54,
              color: SofraColors.ochre,
            ),
            const SizedBox(height: 14),
            Text(
              l10n.cartEmpty,
              style: Theme.of(context).textTheme.titleLarge,
            ),
            const SizedBox(height: 6),
            Text(
              l10n.cartEmptyHint,
              textAlign: TextAlign.center,
              style: const TextStyle(color: SofraColors.muted),
            ),
            const SizedBox(height: 20),
            OutlinedButton(
              onPressed: () => context.go('/chat'),
              child: Text(l10n.chat),
            ),
          ],
        ),
      ),
    );
  }
}

class _SignInNotice extends StatelessWidget {
  const _SignInNotice({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: SofraColors.ochre.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: SofraColors.ochre.withValues(alpha: 0.4)),
      ),
      child: Row(
        children: [
          const Icon(Icons.lock_outline, color: SofraColors.ochre),
          const SizedBox(width: 10),
          Expanded(
            child: Text(text, style: const TextStyle(height: 1.4)),
          ),
        ],
      ),
    );
  }
}
