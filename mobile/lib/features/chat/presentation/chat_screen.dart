import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../../../core/bidi.dart';

import '../../auth/presentation/sign_in_sheet.dart';
import '../../checkout/data/address_search.dart';
import '../../checkout/data/delivery_location.dart';
import '../../checkout/presentation/checkout_summary_card.dart';
import '../../checkout/presentation/delivery_tracking_map.dart';
import '../../checkout/presentation/location_picker_sheet.dart';
import '../models/catalog_search_result.dart';
import '../models/chat_entry.dart';
import '../data/speech_adapters.dart';
import '../view_models/chat_view_model.dart';
import '../../courier/data/courier_repository.dart';
import '../../courier/presentation/courier_screen.dart';

Future<bool?> _showSignIn(
  BuildContext context,
  ChatViewModel viewModel, {
  bool courierMode = false,
}) {
  return showModalBottomSheet<bool>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    backgroundColor: const Color(0xFFFFFCF6),
    builder: (_) =>
        SignInSheet(viewModel: viewModel, initialCourierMode: courierMode),
  );
}

/// Cancellation always asks for a reason: the backend requires one and uses it
/// to distinguish a direct cancel from a store-facing cancellation request.
Future<void> _showCancelDialog(
  BuildContext context,
  ChatViewModel viewModel,
  String orderId,
) async {
  final reason = TextEditingController();
  try {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('إلغاء الطلب'),
        content: TextField(
          controller: reason,
          minLines: 1,
          maxLines: 3,
          autofocus: true,
          decoration: const InputDecoration(labelText: 'سبب الإلغاء'),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('تراجع'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('تأكيد الإلغاء'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    final ok = await viewModel.cancelOrder(orderId, reason.text);
    if (!context.mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          ok
              ? viewModel.selectedOrder?.id == orderId &&
                      viewModel.selectedOrder?.hasPendingCancellationRequest ==
                          true
                  ? 'أُرسل طلب الإلغاء بانتظار موافقة المطعم.'
                  : 'تم إلغاء الطلب.'
              : viewModel.orderError ?? 'تعذّر إلغاء الطلب.',
        ),
      ),
    );
  } finally {
    reason.dispose();
  }
}

class ChatScreen extends StatefulWidget {
  const ChatScreen({
    super.key,
    this.speechInput,
    this.speechOutput,
    this.courierRepository,
    this.addressSearch,
    this.courierSurface = false,
  });

  final SpeechInputAdapter? speechInput;
  final SpeechOutputAdapter? speechOutput;
  final CourierRepository? courierRepository;
  final AddressSearchRepository? addressSearch;

  /// Courier-surface builds (SOFRA_SURFACE=courier) open the courier
  /// sign-in directly and continue into the courier dashboard.
  final bool courierSurface;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final TextEditingController _composer = TextEditingController();
  final ScrollController _scrollController = ScrollController();
  late final SpeechInputAdapter _speechInput;
  late final SpeechOutputAdapter _speechOutput;

  bool _isListening = false;
  bool _speechAvailable = false;
  int? _speakingIndex;

  @override
  void initState() {
    super.initState();
    _speechInput = widget.speechInput ?? PlatformSpeechInputAdapter();
    _speechOutput = widget.speechOutput ?? PlatformSpeechOutputAdapter();
    if (widget.courierSurface) {
      WidgetsBinding.instance.addPostFrameCallback(
        (_) => unawaited(_enterCourierSurface()),
      );
    }
  }

  Future<void> _enterCourierSurface() async {
    // Session restore is asynchronous; give it a brief chance to land so a
    // signed-in courier reload does not flash the sign-in sheet.
    await Future<void>.delayed(const Duration(milliseconds: 600));
    if (!mounted) return;
    final viewModel = context.read<ChatViewModel>();
    if (!viewModel.isSignedIn) {
      final signedIn = await _showSignIn(
        context,
        viewModel,
        courierMode: true,
      );
      if (signedIn != true || !mounted) return;
    }
    if (widget.courierRepository == null || !mounted) return;
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => CourierScreen(repository: widget.courierRepository!),
      ),
    );
  }

  @override
  void dispose() {
    _composer.dispose();
    _scrollController.dispose();
    unawaited(_speechInput.stop());
    unawaited(_speechOutput.stop());
    super.dispose();
  }

  Future<void> _toggleListening() async {
    if (_isListening) {
      await _stopListening();
      return;
    }

    try {
      if (!_speechAvailable) {
        _speechAvailable = await _speechInput.initialize(
          onStatus: (status) {
            if (status == 'done' || status == 'notListening') {
              if (mounted) setState(() => _isListening = false);
            }
          },
          onError: () {
            if (mounted) {
              setState(() => _isListening = false);
              _showMessage('تعذر بدء الاستماع. يمكنك كتابة طلبك بدلاً من ذلك.');
            }
          },
        );
      }

      if (!_speechAvailable) {
        _showMessage('الإدخال الصوتي غير متاح على هذا الجهاز حالياً.');
        return;
      }

      setState(() => _isListening = true);
      await _speechInput.listen(
        localeId: 'ar_JO',
        listenFor: const Duration(seconds: 30),
        pauseFor: const Duration(seconds: 3),
        onResult: (text, isFinal) => _onSpeechResult(text, isFinal),
      );
    } on SpeechInputException {
      if (mounted) {
        setState(() => _isListening = false);
        _showMessage('تعذر بدء الاستماع. يمكنك كتابة طلبك بدلاً من ذلك.');
      }
    } on PlatformException {
      if (mounted) {
        setState(() => _isListening = false);
        _showMessage('تعذر استخدام الميكروفون. تحقق من الإذن وحاول مجدداً.');
      }
    } on MissingPluginException {
      if (mounted) {
        setState(() => _isListening = false);
        _showMessage('الإدخال الصوتي غير مهيأ لهذه المنصة بعد.');
      }
    }
  }

  Future<bool> _stopListening() async {
    try {
      await _speechInput.stop();
    } on PlatformException {
      if (mounted) _showMessage('تعذر إيقاف الاستماع.');
      return false;
    } on MissingPluginException {
      if (mounted) _showMessage('الإدخال الصوتي غير مهيأ لهذه المنصة بعد.');
      return false;
    }
    if (mounted) setState(() => _isListening = false);
    return true;
  }

  void _onSpeechResult(String text, bool isFinal) {
    _composer.value = TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: text.length),
    );
    if (isFinal && mounted) {
      setState(() => _isListening = false);
    }
  }

  Future<void> _toggleSpeech(int index, String text) async {
    if (_speakingIndex != null) {
      if (_speakingIndex == index) {
        await _stopSpeaking();
        return;
      }
      await _stopSpeaking();
    }

    if (_isListening && !await _stopListening()) {
      return;
    }

    if (!mounted) return;
    setState(() => _speakingIndex = index);
    try {
      await _speechOutput.speak(text);
    } on SpeechOutputException {
      if (mounted) {
        _showMessage('الصوت العربي غير متاح على هذا الجهاز حالياً.');
      }
    } on PlatformException {
      if (mounted) _showMessage('تعذر تشغيل الرد صوتياً. حاول مرة أخرى.');
    } on MissingPluginException {
      if (mounted) _showMessage('إخراج الصوت غير مهيأ لهذه المنصة بعد.');
    } finally {
      if (mounted && _speakingIndex == index) {
        setState(() => _speakingIndex = null);
      }
    }
  }

  Future<void> _stopSpeaking() async {
    try {
      await _speechOutput.stop();
    } on PlatformException {
      if (mounted) _showMessage('تعذر إيقاف الصوت.');
    } on MissingPluginException {
      if (mounted) _showMessage('إخراج الصوت غير مهيأ لهذه المنصة بعد.');
    } finally {
      if (mounted) setState(() => _speakingIndex = null);
    }
  }

  void _showMessage(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _send([String? suggestion]) async {
    final text = suggestion ?? _composer.text;
    if (text.trim().isEmpty) return;
    final viewModel = context.read<ChatViewModel>();
    if (_isListening && !await _stopListening()) return;
    if (!mounted) return;
    _composer.clear();
    await viewModel.send(text);
    if (!mounted) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 280),
          curve: Curves.easeOut,
        );
      }
    });
  }

  void _openDraft() {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      backgroundColor: const Color(0xFFFFFCF6),
      builder: (context) => DraftOrderSheet(addressSearch: widget.addressSearch),
    );
  }

  @override
  Widget build(BuildContext context) {
    final viewModel = context.watch<ChatViewModel>();
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 20,
        title: const _BrandHeader(),
        actions: [
          IconButton(
            onPressed: viewModel.hasDraft ? _openDraft : null,
            tooltip: 'مسودة الطلب',
            icon: Badge(
              isLabelVisible: viewModel.hasDraft,
              label: Text('${viewModel.draftLines.length}'),
              child: const Icon(Icons.shopping_bag_outlined),
            ),
          ),
          _OrdersAction(viewModel: viewModel),
                     _AccountAction(
             viewModel: viewModel,
             courierRepository: widget.courierRepository,
           ),
          const SizedBox(width: 8),
        ],
      ),
      body: SafeArea(
        top: false,
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 720),
            child: Column(
              children: [
                const _ConversationContext(),
                Expanded(
                  child: ListView.builder(
                    controller: _scrollController,
                    padding: const EdgeInsets.fromLTRB(18, 12, 18, 20),
                    itemCount:
                        viewModel.entries.length +
                        (viewModel.isSending ? 1 : 0) +
                        (viewModel.lastOrder != null ? 1 : 0),
                    itemBuilder: (context, index) {
                      if (index >= viewModel.entries.length) {
                        if (index == viewModel.entries.length &&
                            viewModel.isSending) {
                          return const _TypingIndicator();
                        }
                        return _TrackingCard(viewModel: viewModel);
                      }
                      final entry = viewModel.entries[index];
                      return _ChatMessage(
                        entry: entry,
                        isSpeaking: _speakingIndex == index,
                        onSpeak: entry.isUser
                            ? null
                            : () => _toggleSpeech(index, entry.text),
                      );
                    },
                  ),
                ),
                if (viewModel.entries.length == 1) _QuickPrompts(onSend: _send),
                _Composer(
                  controller: _composer,
                  isListening: _isListening,
                  onSend: _send,
                  onToggleListening: _toggleListening,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _BrandHeader extends StatelessWidget {
  const _BrandHeader();

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Container(
          width: 42,
          height: 42,
          decoration: BoxDecoration(
            color: const Color(0xFF31594D),
            borderRadius: BorderRadius.circular(15),
          ),
          child: const Icon(
            Icons.restaurant_menu_rounded,
            color: Color(0xFFFFFCF6),
            size: 23,
          ),
        ),
        const SizedBox(width: 11),
        const Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'سُفرة',
              style: TextStyle(
                fontSize: 20,
                height: 1.1,
                fontWeight: FontWeight.w800,
                color: Color(0xFF203C34),
              ),
            ),
            SizedBox(height: 4),
            Text(
              'اطلبها بطريقتك',
              style: TextStyle(
                fontSize: 11,
                color: Color(0xFF64756D),
                fontWeight: FontWeight.w500,
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class _ConversationContext extends StatelessWidget {
  const _ConversationContext();

  @override
  Widget build(BuildContext context) {
    final viewModel = context.watch<ChatViewModel>();
    final String text;
    final IconData trailing;
    switch (viewModel.mode) {
      case ChatMode.assistant:
        text = viewModel.assistantAvailable
            ? 'وضع المساعد الذكي مفعّل (نص/صوت حسب توفر الجهاز).'
            : 'وضع المساعد محدد، لكن الخدمة غير متاحة حالياً؛ سيتم استخدام البحث المنشور عند الحاجة.';
        trailing = viewModel.assistantAvailable
            ? Icons.check_circle_outline
            : Icons.info_outline;
        break;
      case ChatMode.catalog:
        text = 'بحث مباشر في القوائم المنشورة فقط.';
        trailing = Icons.search;
        break;
      case ChatMode.auto:
        text = viewModel.assistantAvailable
            ? 'الوضع التلقائي: يستخدم المساعد عند توفره، مع الرجوع للبحث المنشور عند التعذر.'
            : 'بحث مباشر في القوائم المنشورة؛ المساعد الذكي غير متاح حالياً.';
        trailing = viewModel.assistantAvailable
            ? Icons.auto_awesome
            : Icons.lock_outline;
        break;
    }
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.fromLTRB(18, 5, 18, 0),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: const Color(0xFFE7EDE5),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Icon(Icons.auto_awesome, size: 17, color: Color(0xFF31594D)),
              const SizedBox(width: 9),
              Expanded(
                child: Text(
                  text,
                  style: const TextStyle(
                    fontSize: 13,
                    color: Color(0xFF31594D),
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
              Icon(trailing, size: 16, color: const Color(0xFF65786C)),
            ],
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              _ModeChip(
                label: 'تلقائي',
                selected: viewModel.mode == ChatMode.auto,
                onTap: () => context.read<ChatViewModel>().setMode(ChatMode.auto),
              ),
              _ModeChip(
                label: 'مساعد',
                selected: viewModel.mode == ChatMode.assistant,
                onTap: () =>
                    context.read<ChatViewModel>().setMode(ChatMode.assistant),
              ),
              _ModeChip(
                label: 'قوائم',
                selected: viewModel.mode == ChatMode.catalog,
                onTap: () => context.read<ChatViewModel>().setMode(ChatMode.catalog),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _ModeChip extends StatelessWidget {
  const _ModeChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return ChoiceChip(
      label: Text(label),
      selected: selected,
      onSelected: (_) => onTap(),
      visualDensity: VisualDensity.compact,
      labelStyle: TextStyle(
        fontSize: 12,
        fontWeight: FontWeight.w600,
        color: selected ? Colors.white : const Color(0xFF31594D),
      ),
      selectedColor: const Color(0xFF31594D),
      backgroundColor: const Color(0xFFFFFCF6),
      side: const BorderSide(color: Color(0xFFDCE3D9)),
    );
  }
}

class _QuickPrompts extends StatelessWidget {
  const _QuickPrompts({required this.onSend});

  final Future<void> Function(String) onSend;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(18, 0, 18, 10),
      child: Align(
        alignment: AlignmentDirectional.centerStart,
        child: Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            _PromptChip(
              icon: Icons.lunch_dining_outlined,
              label: 'وجبة مشبعة',
              onTap: () => onSend('بدي وجبة مشبعة'),
            ),
            _PromptChip(
              icon: Icons.eco_outlined,
              label: 'إشي خفيف',
              onTap: () => onSend('بدي إشي خفيف'),
            ),
            _PromptChip(
              icon: Icons.local_fire_department_outlined,
              label: 'حار ولذيذ',
              onTap: () => onSend('بدي أكلة حارة'),
            ),
          ],
        ),
      ),
    );
  }
}

class _PromptChip extends StatelessWidget {
  const _PromptChip({
    required this.icon,
    required this.label,
    required this.onTap,
  });

  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return ActionChip(
      onPressed: onTap,
      avatar: Icon(icon, size: 17, color: const Color(0xFF31594D)),
      label: Text(label),
      labelStyle: const TextStyle(
        fontSize: 12,
        color: Color(0xFF31594D),
        fontWeight: FontWeight.w600,
      ),
      backgroundColor: const Color(0xFFFFFCF6),
      side: const BorderSide(color: Color(0xFFDCE3D9)),
      padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 4),
    );
  }
}

class _ChatMessage extends StatelessWidget {
  const _ChatMessage({
    required this.entry,
    required this.isSpeaking,
    required this.onSpeak,
  });

  final ChatEntry entry;
  final bool isSpeaking;
  final VoidCallback? onSpeak;

  @override
  Widget build(BuildContext context) {
    final background = entry.isUser
        ? const Color(0xFF31594D)
        : const Color(0xFFFFFCF6);
    final foreground = entry.isUser
        ? Colors.white
        : entry.isError
        ? const Color(0xFF8A352B)
        : const Color(0xFF233B33);

    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Align(
        alignment: entry.isUser
            ? AlignmentDirectional.centerStart
            : AlignmentDirectional.centerEnd,
        child: ConstrainedBox(
          constraints: BoxConstraints(
            maxWidth: MediaQuery.sizeOf(context).width * 0.88,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 15,
                  vertical: 12,
                ),
                decoration: BoxDecoration(
                  color: background,
                  borderRadius: BorderRadiusDirectional.only(
                    topStart: const Radius.circular(19),
                    topEnd: const Radius.circular(19),
                    bottomStart: Radius.circular(entry.isUser ? 5 : 19),
                    bottomEnd: Radius.circular(entry.isUser ? 19 : 5),
                  ),
                  border: entry.isUser
                      ? null
                      : Border.all(color: const Color(0xFFE7E5DC)),
                ),
                child: Text(
                  entry.text,
                  style: TextStyle(
                    color: foreground,
                    fontSize: 14,
                    height: 1.55,
                  ),
                ),
              ),
              if (!entry.isUser)
                Align(
                  alignment: AlignmentDirectional.centerEnd,
                  child: IconButton(
                    onPressed: onSpeak,
                    tooltip: isSpeaking ? 'إيقاف القراءة' : 'تشغيل الرد صوتياً',
                    icon: Icon(
                      isSpeaking
                          ? Icons.stop_circle_outlined
                          : Icons.volume_up_outlined,
                    ),
                    visualDensity: VisualDensity.compact,
                  ),
                ),
              if (entry.results.isNotEmpty) ...[
                const SizedBox(height: 10),
                ...entry.results.map(
                  (result) => _CatalogResultCard(result: result),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _CatalogResultCard extends StatelessWidget {
  const _CatalogResultCard({required this.result});

  final CatalogSearchResult result;

  @override
  Widget build(BuildContext context) {
    final canAdd = result.canAdd;
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      decoration: BoxDecoration(
        color: const Color(0xFFFFFCF6),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0xFFE4E2D9)),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (result.imageUrl != null)
            Image.network(
              result.imageUrl!,
              height: 132,
              fit: BoxFit.cover,
              errorBuilder: (context, error, stackTrace) =>
                  const _FoodArtwork(),
              loadingBuilder: (context, child, progress) {
                if (progress == null) return child;
                return const SizedBox(height: 132, child: _FoodArtwork());
              },
            )
          else
            const _FoodArtwork(),
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 12, 14, 14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        result.itemName,
                        style: const TextStyle(
                          color: Color(0xFF233B33),
                          fontSize: 17,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                    Text(
                      result.formattedPrice,
                      style: const TextStyle(
                        color: Color(0xFF31594D),
                        fontWeight: FontWeight.w800,
                        fontSize: 14,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 6),
                Text(
                  '${result.brandName} · ${result.branchName}',
                  style: const TextStyle(
                    fontSize: 12,
                    color: Color(0xFF65756D),
                  ),
                ),
                if (result.description != null &&
                    result.description!.trim().isNotEmpty) ...[
                  const SizedBox(height: 7),
                  Text(
                    result.description!,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 12,
                      height: 1.4,
                      color: Color(0xFF4D5C55),
                    ),
                  ),
                ],
                const SizedBox(height: 11),
                Row(
                  children: [
                    Icon(
                      canAdd ? Icons.check_circle_outline : Icons.schedule,
                      size: 16,
                      color: canAdd
                          ? const Color(0xFF397056)
                          : const Color(0xFF8A6A31),
                    ),
                    const SizedBox(width: 5),
                    Expanded(
                      child: Text(
                        canAdd ? 'متاح الآن' : 'غير متاح حالياً',
                        style: TextStyle(
                          color: canAdd
                              ? const Color(0xFF397056)
                              : const Color(0xFF8A6A31),
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                    FilledButton.tonalIcon(
                      onPressed: canAdd
                          ? () {
                              final result = context
                                  .read<ChatViewModel>()
                                  .addToDraft(this.result);
                              final message = switch (result) {
                                DraftAddResult.added => null,
                                DraftAddResult.unavailable =>
                                  this.result.unavailableReason,
                                DraftAddResult.closedBranch =>
                                  this.result.unavailableReason,
                                DraftAddResult.differentBranch =>
                                  'يمكن جمع الأصناف من فرع واحد في المسودة.',
                              };
                              if (message != null) {
                                ScaffoldMessenger.of(context).showSnackBar(
                                  SnackBar(content: Text(message)),
                                );
                              }
                            }
                          : null,
                      icon: const Icon(Icons.add, size: 18),
                      label: const Text('أضف'),
                      style: FilledButton.styleFrom(
                        minimumSize: const Size(82, 42),
                        padding: const EdgeInsets.symmetric(horizontal: 12),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _FoodArtwork extends StatelessWidget {
  const _FoodArtwork();

  @override
  Widget build(BuildContext context) {
    return Container(
      height: 132,
      decoration: const BoxDecoration(
        gradient: LinearGradient(
          colors: [Color(0xFFE6E9D9), Color(0xFFF4E6D0)],
          begin: AlignmentDirectional.topStart,
          end: AlignmentDirectional.bottomEnd,
        ),
      ),
      child: const Center(
        child: Icon(
          Icons.restaurant_rounded,
          size: 39,
          color: Color(0xFF6D8576),
        ),
      ),
    );
  }
}

class _TypingIndicator extends StatelessWidget {
  const _TypingIndicator();

  @override
  Widget build(BuildContext context) {
    return Align(
      alignment: AlignmentDirectional.centerEnd,
      child: Container(
        margin: const EdgeInsets.only(bottom: 14),
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 13),
        decoration: BoxDecoration(
          color: const Color(0xFFFFFCF6),
          borderRadius: BorderRadius.circular(18),
        ),
        child: const Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            SizedBox(
              width: 16,
              height: 16,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            SizedBox(width: 10),
            Text('سُفرة تبحث في القوائم المنشورة…'),
          ],
        ),
      ),
    );
  }
}

class _Composer extends StatelessWidget {
  const _Composer({
    required this.controller,
    required this.isListening,
    required this.onSend,
    required this.onToggleListening,
  });

  final TextEditingController controller;
  final bool isListening;
  final Future<void> Function() onSend;
  final Future<void> Function() onToggleListening;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.fromLTRB(14, 9, 14, 12),
      decoration: const BoxDecoration(
        color: Color(0xFFF4F3EB),
        border: Border(top: BorderSide(color: Color(0xFFE5E3D8))),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          IconButton.filled(
            onPressed: () => onToggleListening(),
            tooltip: isListening ? 'إيقاف الاستماع' : 'تحدث إلى سفرة',
            style: IconButton.styleFrom(
              backgroundColor: isListening
                  ? const Color(0xFFB6493E)
                  : const Color(0xFFE6EAE1),
              foregroundColor: isListening
                  ? Colors.white
                  : const Color(0xFF31594D),
              minimumSize: const Size(48, 48),
            ),
            icon: Icon(isListening ? Icons.stop_rounded : Icons.mic_none),
          ),
          const SizedBox(width: 9),
          Expanded(
            child: TextField(
              controller: controller,
              minLines: 1,
              maxLines: 4,
              textInputAction: TextInputAction.send,
              onSubmitted: (_) => onSend(),
              decoration: InputDecoration(
                hintText: isListening
                    ? 'أستمع إليك…'
                    : 'اكتب أو احكِ شو نفسك فيه',
                hintStyle: const TextStyle(
                  fontSize: 13,
                  color: Color(0xFF7C877F),
                ),
                prefixIcon: const Icon(
                  Icons.chat_bubble_outline,
                  color: Color(0xFF68796F),
                  size: 20,
                ),
              ),
            ),
          ),
          const SizedBox(width: 9),
          IconButton.filled(
            onPressed: () => onSend(),
            tooltip: 'إرسال الطلب',
            style: IconButton.styleFrom(
              backgroundColor: const Color(0xFF31594D),
              foregroundColor: Colors.white,
              minimumSize: const Size(50, 50),
            ),
            icon: const Icon(Icons.arrow_upward_rounded),
          ),
        ],
      ),
    );
  }
}

class DraftOrderSheet extends StatefulWidget {
  const DraftOrderSheet({super.key, this.addressSearch});

  final AddressSearchRepository? addressSearch;

  @override
  State<DraftOrderSheet> createState() => _DraftOrderSheetState();
}

class _DraftOrderSheetState extends State<DraftOrderSheet> {
  final _address = TextEditingController();
  final _coupon = TextEditingController();
  final _points = TextEditingController();

  @override
  void initState() {
    super.initState();
    final saved = context.read<ChatViewModel>().savedLocation;
    if (saved != null) _address.text = saved.address;
  }

  @override
  void dispose() {
    _address.dispose();
    _coupon.dispose();
    _points.dispose();
    super.dispose();
  }

  List<String> get _coupons => _coupon.text.split(',');
  int get _pointsValue => int.tryParse(_points.text.trim()) ?? 0;

  Future<void> _openLocationPicker() async {
    final viewModel = context.read<ChatViewModel>();
    final saved = await showModalBottomSheet<SavedDeliveryLocation>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      backgroundColor: const Color(0xFFFFFCF6),
      builder: (_) => DeliveryLocationPickerSheet(
        store: viewModel.locationStore,
        initialLocation: viewModel.savedLocation,
        locationSource: viewModel.locationSource,
        useTestLocation: !viewModel.locationIsDevice,
        addressSearch: widget.addressSearch,
        onSaved: (location) => unawaited(viewModel.setDeliveryLocation(location)),
      ),
    );
    if (saved != null && mounted) {
      setState(() => _address.text = saved.address);
    }
  }

  Future<void> _requote({
    List<String>? couponCodes,
    int? loyaltyPoints,
  }) async {
    final viewModel = context.read<ChatViewModel>();
    final address = _address.text.trim();
    if (!isValidDeliveryAddress(address)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('أدخل عنوان توصيل واضح أولاً.')),
      );
      return;
    }
    final orderable = await viewModel.checkBranchOrderability(null);
    if (!mounted || !orderable) return;
    await viewModel.requote(
      deliveryAddress: address,
      couponCodes: couponCodes ?? _coupons,
      loyaltyPoints: loyaltyPoints ?? _pointsValue,
    );
  }

  Future<void> _confirm() async {
    final viewModel = context.read<ChatViewModel>();
    if (!viewModel.isSignedIn) {
      // The button labels itself "سجّل الدخول لتأكيد الطلب"; it must actually
      // open the sign-in sheet, then continue with the same draft.
      final signedIn = await _showSignIn(context, viewModel);
      if (signedIn != true || !mounted) return;
    }
    final address = _address.text.trim();
    if (!isValidDeliveryAddress(address)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('أدخل عنوان توصيل واضح (5 إلى 512 حرفاً).'),
        ),
      );
      return;
    }
    final orderable = await viewModel.checkBranchOrderability(null);
    if (!mounted || !orderable) return;
    final quote = viewModel.lastQuote;
    final placed = await viewModel.placeOrder(
      deliveryAddress: address,
      // The summary card owns these inputs once a quote exists: only values
      // that were actually re-quoted may reach the order payload.
      couponCodes: quote == null ? _coupons : null,
      loyaltyPoints: quote == null ? _pointsValue : null,
    );
    if (!mounted) return;
    if (placed) Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final viewModel = context.watch<ChatViewModel>();
    final lines = viewModel.draftLines;
    final total = lines.fold<double>(
      0,
      (sum, line) => sum + line.item.price * line.quantity,
    );
    final quote = viewModel.lastQuote;
    final location = viewModel.savedLocation;

    return SafeArea(
      child: Padding(
        padding: EdgeInsets.fromLTRB(
          20,
          2,
          20,
          20 + MediaQuery.viewInsetsOf(context).bottom,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              'مسودة طلبك',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 5),
            const Text(
              'راجع اختياراتك وعدّل الكميات داخل المحادثة.',
              style: TextStyle(fontSize: 13, color: Color(0xFF65756D)),
            ),
            const SizedBox(height: 16),
            if (lines.isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 20),
                child: Text('لم تضف أصنافاً إلى المسودة بعد.'),
              )
            else ...[
              Flexible(
                child: ListView.separated(
                  shrinkWrap: true,
                  itemCount: lines.length,
                  separatorBuilder: (_, _) => const Divider(height: 22),
                  itemBuilder: (context, index) {
                    final line = lines[index];
                    return Row(
                      children: [
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                line.item.itemName,
                                style: const TextStyle(
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                              Text(
                                line.item.formattedPrice,
                                style: const TextStyle(
                                  color: Color(0xFF65756D),
                                  fontSize: 12,
                                ),
                              ),
                            ],
                          ),
                        ),
                        IconButton(
                          tooltip: 'تقليل الكمية',
                          onPressed: () => viewModel.changeDraftQuantity(
                            line.item.itemId,
                            -1,
                          ),
                          icon: const Icon(Icons.remove_circle_outline),
                        ),
                        Text('${line.quantity}'),
                        IconButton(
                          tooltip: 'زيادة الكمية',
                          onPressed: () => viewModel.changeDraftQuantity(
                            line.item.itemId,
                            1,
                          ),
                          icon: const Icon(Icons.add_circle_outline),
                        ),
                        IconButton(
                          tooltip: 'حذف الصنف',
                          onPressed: () =>
                              viewModel.removeDraftLine(line.item.itemId),
                          icon: const Icon(
                            Icons.delete_outline,
                            color: Color(0xFF8A352B),
                          ),
                        ),
                      ],
                    );
                  },
                ),
              ),
              const SizedBox(height: 12),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  const Text(
                    'المجموع التقديري للأصناف',
                    style: TextStyle(fontWeight: FontWeight.w700),
                  ),
                  Text(
                    amountText(total.toString()),
                    style: const TextStyle(
                      color: Color(0xFF31594D),
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 14),
              TextField(
                controller: _address,
                minLines: 1,
                maxLines: 2,
                enabled: !viewModel.isCheckingOut,
                decoration: const InputDecoration(
                  labelText: 'عنوان التوصيل',
                  isDense: true,
                ),
              ),
              const SizedBox(height: 8),
              OutlinedButton.icon(
                onPressed: viewModel.isCheckingOut ? null : _openLocationPicker,
                icon: const Icon(Icons.map_outlined, size: 18),
                label: Text(
                  location == null
                      ? 'اختر موقع التوصيل على الخريطة'
                      : 'تعديل الموقع: ${location.coordinatesLabel}',
                ),
              ),
              const SizedBox(height: 8),
              if (quote == null) ...[
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _coupon,
                        enabled: !viewModel.isCheckingOut,
                        decoration: const InputDecoration(
                          labelText: 'أكواد الخصم (افصل بينها بفاصلة)',
                          isDense: true,
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    SizedBox(
                      width: 100,
                      child: TextField(
                        controller: _points,
                        enabled: !viewModel.isCheckingOut,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(
                          labelText: 'النقاط',
                          isDense: true,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                OutlinedButton.icon(
                  onPressed: viewModel.isCheckingOut ? null : _requote,
                  icon: const Icon(Icons.calculate_outlined, size: 18),
                  label: const Text('احسب الإجمالي مجدداً'),
                ),
              ] else ...[
                Flexible(
                  child: SingleChildScrollView(
                    child: CheckoutSummaryCard(
                      quote: quote,
                      onRequote: (coupons, points) => _requote(
                        couponCodes: coupons,
                        loyaltyPoints: points,
                      ),
                      busy: viewModel.isCheckingOut,
                      error: viewModel.checkoutError,
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 8),
              const Text(
                'الإجمالي النهائي ورسوم التوصيل يحسبهما الخادم بعد التأكيد، '
                'ولا تُخصم أي قيمة في التطبيق.',
                style: TextStyle(
                  fontSize: 12,
                  height: 1.4,
                  color: Color(0xFF7A6749),
                ),
              ),
              if (!viewModel.locationIsDevice || location != null) ...[
                const SizedBox(height: 8),
                Text(
                  location == null
                      ? 'تنبيه: إحداثيات التوصيل الحالية مضبوطة بنقطة اختبار، '
                          'وليست موقع جهازك الفعلي. اختر موقعاً على الخريطة قبل التأكيد.'
                      : 'موقع التوصيل المحفوظ: ${location.coordinatesLabel}'
                          '${viewModel.locationIsDevice ? '' : ' (ليس موقع الجهاز تلقائياً)'}',
                  style: const TextStyle(
                    fontSize: 12,
                    height: 1.4,
                    fontWeight: FontWeight.w700,
                    color: Color(0xFF9A4B1F),
                  ),
                ),
              ] else ...[
                const SizedBox(height: 8),
                const Text(
                  'سيُطلب موقعك الفعلي من الجهاز عند تأكيد الطلب، ولا '
                  'يُتتبَّع في الخلفية.',
                  style: TextStyle(
                    fontSize: 12,
                    height: 1.4,
                    color: Color(0xFF7A6749),
                  ),
                ),
              ],
              if (quote == null && viewModel.checkoutError != null) ...[
                const SizedBox(height: 8),
                Text(
                  viewModel.checkoutError!,
                  style: TextStyle(
                    color: Theme.of(context).colorScheme.error,
                    fontSize: 12,
                  ),
                ),
              ],
              const SizedBox(height: 12),
              FilledButton.icon(
                onPressed: viewModel.isCheckingOut ? null : _confirm,
                icon: viewModel.isCheckingOut
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.check_circle_outline),
                label: Text(
                  viewModel.isSignedIn ? 'تأكيد الطلب' : 'سجّل الدخول لتأكيد الطلب',
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _AccountAction extends StatelessWidget {
  const _AccountAction({required this.viewModel, this.courierRepository});

  final ChatViewModel viewModel;
  final CourierRepository? courierRepository;

  void _openProfile(BuildContext context) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      backgroundColor: const Color(0xFFFFFCF6),
      builder: (_) => _ProfileSheet(
        viewModel: viewModel,
        courierRepository: courierRepository,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (viewModel.isSignedIn) {
      return IconButton(
        onPressed: () => _openProfile(context),
        tooltip: 'الحساب',
        icon: const Icon(Icons.person_outline),
      );
    }
    return TextButton(
      onPressed: () => unawaited(_showSignIn(context, viewModel)),
      child: const Text('دخول'),
    );
  }
}

class _OrdersAction extends StatelessWidget {
  const _OrdersAction({required this.viewModel});

  final ChatViewModel viewModel;

  Future<void> _open(BuildContext context) async {
    if (!viewModel.isSignedIn) {
      final signedIn = await _showSignIn(context, viewModel);
      if (signedIn != true || !context.mounted) return;
    }
    if (!context.mounted) return;
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      backgroundColor: const Color(0xFFFFFCF6),
      builder: (_) => const _OrdersSheet(),
    );
  }

  @override
  Widget build(BuildContext context) {
    return IconButton(
      onPressed: () => unawaited(_open(context)),
      tooltip: 'طلباتي',
      icon: const Icon(Icons.receipt_long_outlined),
    );
  }
}

class _ProfileSheet extends StatefulWidget {
  const _ProfileSheet({required this.viewModel, this.courierRepository});

  final ChatViewModel viewModel;
  final CourierRepository? courierRepository;

  @override
  State<_ProfileSheet> createState() => _ProfileSheetState();
}

class _ProfileSheetState extends State<_ProfileSheet> {
  @override
  void initState() {
    super.initState();
    // The model notifies synchronously before its first await; starting the
    // load after the frame avoids notifying listeners during this build.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) unawaited(widget.viewModel.loadProfile());
    });
  }

  @override
  Widget build(BuildContext context) {
    final viewModel = context.watch<ChatViewModel>();
    final profile = viewModel.profile;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 2, 20, 20),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text(
              'الحساب',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 12),
            if (viewModel.isLoadingProfile)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 18),
                child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
              )
            else if (viewModel.profileError != null)
              Text(
                viewModel.profileError!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              )
            else if (profile != null) ...[
              _DetailRow(label: 'رقم الهاتف', value: profile.phone),
              _DetailRow(label: 'حالة الحساب', value: profile.status),
              _DetailRow(
                label: 'الهاتف مفعل',
                value: profile.phoneVerified ? 'نعم' : 'لا',
              ),
              if (profile.globalRole != null)
                _DetailRow(label: 'الصلاحية', value: profile.globalRole!),
            ] else
              const Text('لا توجد بيانات متاحة للحساب.'),
            const SizedBox(height: 18),
            if (widget.courierRepository != null &&
                profile?.globalRole == 'courier') ...[
              FilledButton.tonalIcon(
                onPressed: () {
                  Navigator.of(context).pop();
                  unawaited(
                    Navigator.of(context).push(
                      MaterialPageRoute<void>(
                        builder: (_) => CourierScreen(
                          repository: widget.courierRepository!,
                        ),
                      ),
                    ),
                  );
                },
                icon: const Icon(Icons.delivery_dining, size: 18),
                label: const Text('وضع المندوب'),
              ),
              const SizedBox(height: 8),
            ],
            FilledButton.tonalIcon(
              onPressed: () async {
                await viewModel.signOut();
                if (!context.mounted) return;
                Navigator.of(context).pop();
              },
              icon: const Icon(Icons.logout, size: 18),
              label: const Text('تسجيل الخروج'),
            ),
          ],
        ),
      ),
    );
  }
}

class _OrdersSheet extends StatefulWidget {
  const _OrdersSheet();

  @override
  State<_OrdersSheet> createState() => _OrdersSheetState();
}

class _OrdersSheetState extends State<_OrdersSheet> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) unawaited(context.read<ChatViewModel>().loadOrders());
    });
  }

  @override
  Widget build(BuildContext context) {
    final viewModel = context.watch<ChatViewModel>();
    final orders = viewModel.orders;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 2, 20, 20),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                const Expanded(
                  child: Text(
                    'طلباتي',
                    style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
                  ),
                ),
                IconButton(
                  onPressed: () => unawaited(viewModel.loadOrders()),
                  tooltip: 'تحديث الطلبات',
                  icon: const Icon(Icons.refresh),
                ),
              ],
            ),
            const SizedBox(height: 10),
            if (viewModel.orderError != null)
              Text(
                viewModel.orderError!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            if (orders.isEmpty && viewModel.orderError == null)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 20),
                child: Text('لا توجد طلبات سابقة بعد.'),
              ),
            Flexible(
              child: ListView.separated(
                shrinkWrap: true,
                itemCount: orders.length,
                separatorBuilder: (_, _) => const Divider(height: 8),
                itemBuilder: (context, index) {
                  final order = orders[index];
                  return ListTile(
                    title: Text(
                      'طلب ${order.id.substring(0, order.id.length < 8 ? order.id.length : 8)}',
                    ),
                    subtitle: Text(
                      '${ChatViewModel.statusLabel(order.status)} · '
                      '${order.total} ${order.currency}',
                    ),
                    trailing: const Icon(Icons.chevron_left),
                    onTap: () => showModalBottomSheet<void>(
                      context: context,
                      isScrollControlled: true,
                      showDragHandle: true,
                      backgroundColor: const Color(0xFFFFFCF6),
                      builder: (_) => _OrderDetailSheet(orderId: order.id),
                    ),
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _OrderDetailSheet extends StatefulWidget {
  const _OrderDetailSheet({required this.orderId});

  final String orderId;

  @override
  State<_OrderDetailSheet> createState() => _OrderDetailSheetState();
}

class _OrderDetailSheetState extends State<_OrderDetailSheet> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) {
        unawaited(context.read<ChatViewModel>().openOrder(widget.orderId));
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final viewModel = context.watch<ChatViewModel>();
    final order = viewModel.selectedOrder;
    if (order == null || order.id != widget.orderId) {
      return const SafeArea(
        child: Padding(
          padding: EdgeInsets.symmetric(vertical: 30),
          child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
        ),
      );
    }
    final tracking = viewModel.lastTracking;
    return SafeArea(
      // This sheet carries a live map and a full order timeline, so it must
      // scroll instead of overflowing on a small screen.
      child: SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(
          20,
          2,
          20,
          20 + MediaQuery.viewInsetsOf(context).bottom,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'تفاصيل الطلب ${order.id.substring(0, order.id.length < 8 ? order.id.length : 8)}',
              style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 10),
            _DetailRow(label: 'الحالة', value: ChatViewModel.statusLabel(order.status)),
            _DetailRow(label: 'الإجمالي', value: '${order.total} ${order.currency}'),
            _DetailRow(label: 'العنوان', value: order.deliveryAddress),
            if (order.isTestOrder)
              const Padding(
                padding: EdgeInsets.only(top: 6),
                child: Text(
                  'طلب بيانات اختبار من الخادم.',
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: Color(0xFF9A4B1F),
                  ),
                ),
              ),
            if (order.cancelRequestStatus != null)
              _DetailRow(
                label: 'طلب الإلغاء',
                value: order.cancelRequestStatus!,
              ),
            if (order.items.isNotEmpty) ...[
              const SizedBox(height: 10),
              const Text('الأصناف', style: TextStyle(fontWeight: FontWeight.w700)),
              ...order.items.map(
                (line) => Text(
                  '${line.name} × ${line.quantity} — ${line.lineTotal} ${line.currency}',
                  style: const TextStyle(fontSize: 12),
                ),
              ),
            ],
            if (order.events.isNotEmpty) ...[
              const SizedBox(height: 10),
              const Text('سجل الحالة', style: TextStyle(fontWeight: FontWeight.w700)),
              ...order.events.map(
                (event) => Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(
                    '${ChatViewModel.statusLabel(event.newStatus)} · '
                    '${event.actorLabel}${event.reason == null ? '' : ' · ${event.reason}'}',
                    style: const TextStyle(fontSize: 12),
                  ),
                ),
              ),
            ],
            if (tracking != null) ...[
              _DetailRow(
                label: 'المندوب',
                value: tracking.courier.phone,
              ),
              if (tracking.remainingDistanceM != null)
                _DetailRow(
                  label: 'المسافة المتبقية',
                  value: tracking.remainingDistanceKm! < 1
                      ? '${tracking.remainingDistanceM} م (تقديري)'
                      : '${tracking.remainingDistanceKm!.toStringAsFixed(1)} كم (تقديري)',
                ),
              if (tracking.estimatedMinutesRemaining != null)
                _DetailRow(
                  label: 'الوقت التقديري',
                  value:
                      '${tracking.estimatedMinutesRemaining} دقيقة (حسب سرعة المندوب)',
                ),
              const SizedBox(height: 8),
              DeliveryTrackingMap(tracking: tracking, height: 180),
            ],
            if (viewModel.orderError != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  viewModel.orderError!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
            const SizedBox(height: 12),
            if (order.canCancel && !order.hasPendingCancellationRequest)
              OutlinedButton.icon(
                onPressed: () =>
                    _showCancelDialog(context, viewModel, order.id),
                icon: const Icon(Icons.cancel_outlined, size: 18),
                label: Text(
                  order.cancellationIsRequest
                      ? 'طلب إلغاء (بانتظار المطعم)'
                      : 'إلغاء الطلب',
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _DetailRow extends StatelessWidget {
  const _DetailRow({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 96,
            child: Text(
              label,
              style: const TextStyle(
                fontSize: 12,
                color: Color(0xFF65756D),
              ),
            ),
          ),
          Expanded(child: Text(value, style: const TextStyle(fontSize: 13))),
        ],
      ),
    );
  }
}

class _TrackingCard extends StatelessWidget {
  const _TrackingCard({required this.viewModel});

  final ChatViewModel viewModel;

  @override
  Widget build(BuildContext context) {
    final order = viewModel.lastOrder;
    if (order == null) return const SizedBox.shrink();
    final tracking = viewModel.lastTracking;
    final theme = Theme.of(context);
    return Container(
      margin: const EdgeInsets.only(bottom: 14),
      padding: const EdgeInsets.all(15),
      decoration: BoxDecoration(
        color: const Color(0xFFFFFCF6),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: const Color(0xFFE4E2D9)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Icon(Icons.receipt_long, size: 18, color: Color(0xFF31594D)),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  'طلبك ${order.id.substring(0, order.id.length < 8 ? order.id.length : 8)}',
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
              ),
              Text('${order.total} ${order.currency}'),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            'الحالة: ${ChatViewModel.statusLabel(order.status)}'
            '${viewModel.isPolling ? ' · تحديث تلقائي' : ''}',
            style: const TextStyle(fontSize: 13),
          ),
          if (order.isTestOrder)
            const Padding(
              padding: EdgeInsets.only(top: 4),
              child: Text(
                'طلب بيانات اختبار من الخادم.',
                style: TextStyle(
                  fontSize: 11,
                  color: Color(0xFF9A4B1F),
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          if (order.cancelRequestStatus != null)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                'طلب الإلغاء: ${order.cancelRequestStatus}',
                style: const TextStyle(fontSize: 12, color: Color(0xFF8A6A31)),
              ),
            ),
          if (tracking != null) ...[
            const SizedBox(height: 4),
            Text(
              'المندوب: ${tracking.courier.phone} · '
              'مسافة التتبع ${tracking.trackedDistanceKm.toStringAsFixed(2)} كم'
              ' · ${tracking.pingCount} نقطة موقع',
              style: const TextStyle(fontSize: 12, color: Color(0xFF65756D)),
            ),
            if (tracking.latestLocation != null)
              Text(
                'آخر موقع: ${tracking.latestLocation!.latitude.toStringAsFixed(5)}, '
                '${tracking.latestLocation!.longitude.toStringAsFixed(5)}',
                style: const TextStyle(fontSize: 12, color: Color(0xFF65756D)),
              ),
            const SizedBox(height: 10),
            DeliveryTrackingMap(tracking: tracking),
          ] else
            const Padding(
              padding: EdgeInsets.only(top: 4),
              child: Text(
                'لم يُسند مندوب بعد. سنعرض موقعه هنا عند بدء التوصيل.',
                style: TextStyle(fontSize: 12, color: Color(0xFF65756D)),
              ),
            ),
          if (order.events.isNotEmpty) ...[
            const SizedBox(height: 8),
            const Text(
              'آخر تحديثات الطلب',
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
            ),
            ...order.events.take(3).map(
              (event) => Padding(
                padding: const EdgeInsets.only(top: 3),
                child: Text(
                  '${ChatViewModel.statusLabel(event.newStatus)} · '
                  '${event.actorLabel}',
                  style: const TextStyle(
                    fontSize: 11,
                    color: Color(0xFF65756D),
                  ),
                ),
              ),
            ),
          ],
          if (viewModel.checkoutError != null) ...[
            const SizedBox(height: 6),
            Text(
              viewModel.checkoutError!,
              style: TextStyle(color: theme.colorScheme.error, fontSize: 12),
            ),
          ],
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: viewModel.refreshTracking,
                  icon: const Icon(Icons.refresh, size: 18),
                  label: const Text('تحديث حالة الطلب'),
                ),
              ),
              if (order.canCancel && !order.hasPendingCancellationRequest) ...[
                const SizedBox(width: 8),
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: () => _showCancelDialog(context, viewModel, order.id),
                    icon: const Icon(Icons.cancel_outlined, size: 18),
                    label: const Text('إلغاء'),
                  ),
                ),
              ],
            ],
          ),
        ],
      ),
    );
  }
}
