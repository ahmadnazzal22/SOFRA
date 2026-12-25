import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../data/auth_models.dart';
import '../data/auth_repository.dart';
import 'auth_error_text.dart';

/// Registration step 2: the 6-digit OTP issued by
/// `POST /auth/register` is consumed by `POST /auth/verify-phone`.
class VerifyPhoneScreen extends StatefulWidget {
  const VerifyPhoneScreen({super.key, required this.phone});

  final String phone;

  @override
  State<VerifyPhoneScreen> createState() => _VerifyPhoneScreenState();
}

class _VerifyPhoneScreenState extends State<VerifyPhoneScreen> {
  final _codeController = TextEditingController();
  bool _verifying = false;
  bool _resending = false;
  String? _error;

  @override
  void dispose() {
    _codeController.dispose();
    super.dispose();
  }

  Future<void> _verify() async {
    final l10n = AppLocalizations.of(context);
    final repository = context.read<AuthRepository>();
    setState(() {
      _verifying = true;
      _error = null;
    });
    try {
      await repository.verifyPhone(phone: widget.phone, code: _codeController.text);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(l10n.phoneVerified)),
      );
      context.go('/login');
    } on AuthException catch (error) {
      if (!mounted) return;
      setState(() => _error = authErrorText(l10n, error));
    } finally {
      if (mounted) setState(() => _verifying = false);
    }
  }

  Future<void> _resend() async {
    final l10n = AppLocalizations.of(context);
    final repository = context.read<AuthRepository>();
    setState(() {
      _resending = true;
      _error = null;
    });
    try {
      await repository.resendOtp(phone: widget.phone);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(l10n.codeResent)),
      );
    } on AuthException catch (error) {
      if (!mounted) return;
      setState(() => _error = authErrorText(l10n, error));
    } finally {
      if (mounted) setState(() => _resending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    return Scaffold(
      appBar: AppBar(title: Text(l10n.verifyPhone)),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                l10n.verifyPhoneSubtitle,
                style: Theme.of(context).textTheme.bodyMedium,
              ),
              const SizedBox(height: 8),
              Text(
                widget.phone,
                textDirection: TextDirection.ltr,
                style: Theme.of(context)
                    .textTheme
                    .titleMedium
                    ?.copyWith(color: SofraColors.forest),
              ),
              const SizedBox(height: 24),
              TextField(
                controller: _codeController,
                keyboardType: TextInputType.number,
                autofillHints: const [AutofillHints.oneTimeCode],
                inputFormatters: [
                  FilteringTextInputFormatter.digitsOnly,
                  LengthLimitingTextInputFormatter(6),
                ],
                textDirection: TextDirection.ltr,
                onChanged: (_) => setState(() {}),
                decoration: InputDecoration(
                  labelText: l10n.otpCode,
                  prefixIcon: const Icon(Icons.password_rounded),
                ),
              ),
              if (_error != null) ...[
                const SizedBox(height: 16),
                Text(
                  _error!,
                  key: const Key('verify-phone-error'),
                  style: TextStyle(
                    color: SofraColors.danger,
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
              const SizedBox(height: 24),
              FilledButton(
                onPressed: _verifying || _codeController.text.length != 6
                    ? null
                    : _verify,
                child: _verifying
                    ? const SizedBox(
                        height: 20,
                        width: 20,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: SofraColors.surface,
                        ),
                      )
                    : Text(l10n.confirm),
              ),
              const SizedBox(height: 8),
              TextButton(
                onPressed: _resending ? null : _resend,
                child: Text(l10n.resendCode),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
