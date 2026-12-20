import 'package:flutter/material.dart';

import '../../chat/view_models/chat_view_model.dart';
import '../data/auth_repository.dart';

enum _AuthMode { login, register, otp, mfa, courier }

/// Arabic authentication sheet.
///
/// Every action goes through [ChatViewModel], so a successful sign-in clears
/// stale conversation state and re-probes the assistant in one place. Popping
/// with `true` means the session is usable for checkout.
class SignInSheet extends StatefulWidget {
  const SignInSheet({
    super.key,
    required this.viewModel,
    this.initialCourierMode = false,
  });

  final ChatViewModel viewModel;

  /// Courier-surface builds open the sheet directly in courier mode.
  final bool initialCourierMode;

  @override
  State<SignInSheet> createState() => _SignInSheetState();
}

class _SignInSheetState extends State<SignInSheet> {
  final _phone = TextEditingController();
  final _username = TextEditingController();
  final _password = TextEditingController();
  final _code = TextEditingController();
  late _AuthMode _mode;
  MfaChallenge? _challenge;
  bool _busy = false;
  String? _error;
  String? _message;

  @override
  void initState() {
    super.initState();
    _mode = widget.initialCourierMode ? _AuthMode.courier : _AuthMode.login;
  }

  @override
  void dispose() {
    _phone.dispose();
    _username.dispose();
    _password.dispose();
    _code.dispose();
    super.dispose();
  }

  Future<void> _run(Future<AuthFlowOutcome> Function() action) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
      _message = null;
    });
    try {
      final outcome = await action();
      if (!mounted) return;
      switch (outcome.status) {
        case AuthFlowStatus.signedIn:
          Navigator.of(context).pop(true);
        case AuthFlowStatus.mfaRequired:
          setState(() {
            if (outcome.challenge != null) {
              _challenge = outcome.challenge;
              _mode = _AuthMode.mfa;
            } else {
              _mode = _AuthMode.otp;
            }
            _message = outcome.message;
          });
        case AuthFlowStatus.phoneVerified:
          setState(() {
            _mode = _AuthMode.login;
            _message = outcome.message;
          });
        case AuthFlowStatus.error:
          setState(() => _error = outcome.message ?? 'تعذّر إكمال الطلب حالياً.');
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _submit() {
    if (_mode == _AuthMode.courier) {
      if (_username.text.trim().isEmpty) {
        setState(() => _error = 'أدخل اسم المستخدم.');
        return Future.value();
      }
      if (_password.text.isEmpty) {
        setState(() => _error = 'أدخل كلمة المرور.');
        return Future.value();
      }
      return _run(() => widget.viewModel.loginCourier(
            username: _username.text,
            password: _password.text,
          ));
    }
    if (_mode == _AuthMode.login || _mode == _AuthMode.register) {
      if (_phone.text.trim().isEmpty) {
        setState(() => _error = 'أدخل رقم الهاتف.');
        return Future.value();
      }
      if (_password.text.isEmpty) {
        setState(() => _error = 'أدخل كلمة المرور.');
        return Future.value();
      }
    }
    if (_mode == _AuthMode.otp && _phone.text.trim().isEmpty) {
      setState(() => _error = 'أدخل رقم الهاتف.');
      return Future.value();
    }
    if ((_mode == _AuthMode.otp || _mode == _AuthMode.mfa) &&
        _code.text.trim().isEmpty) {
      setState(() => _error = 'أدخل رمز التحقق.');
      return Future.value();
    }

    switch (_mode) {
      case _AuthMode.courier:
        return Future.value();
      case _AuthMode.login:
        return _run(() => widget.viewModel.login(
              phone: _phone.text,
              password: _password.text,
            ));
      case _AuthMode.register:
        return _run(() => widget.viewModel.register(
              phone: _phone.text,
              password: _password.text,
            ));
      case _AuthMode.otp:
        return _run(() => widget.viewModel.verifyPhone(
              phone: _phone.text,
              code: _code.text,
            ));
      case _AuthMode.mfa:
        final challenge = _challenge;
        if (challenge == null || challenge.isExpired()) {
          setState(() {
            _error = 'انتهت صلاحية رمز التحقق بخطوتين. سجّل الدخول من جديد.';
            _mode = _AuthMode.login;
            _challenge = null;
          });
          return Future.value();
        }
        return _run(() => widget.viewModel.verifyMfa(
              challengeToken: challenge.token,
              code: _code.text,
            ));
    }
  }

  Future<void> _resend() => _run(
        () => widget.viewModel.resendOtp(phone: _phone.text),
      );

  void _switchMode(_AuthMode mode) {
    setState(() {
      _mode = mode;
      _error = null;
      _message = null;
      _code.clear();
      if (mode != _AuthMode.mfa) _challenge = null;
    });
  }

  String get _title => switch (_mode) {
    _AuthMode.courier => 'دخول المندوب',
    _AuthMode.login => 'تسجيل الدخول',
    _AuthMode.register => 'إنشاء حساب',
    _AuthMode.otp => 'تفعيل رقم الهاتف',
    _AuthMode.mfa => 'التحقق بخطوتين',
  };

  String get _description => switch (_mode) {
    _AuthMode.courier => 'أدخل اسم المستخدم وكلمة المرور اللذين أنشأتهما الإدارة.',
    _AuthMode.login => 'أدخل رقم هاتفك وكلمة المرور لإتمام الطلب ومتابعته.',
    _AuthMode.register => 'سنرسل رمز تحقق إلى هاتفك لتفعيل الحساب.',
    _AuthMode.otp => 'أدخل الرمز الذي أرسلناه إلى هاتفك لتفعيل الحساب.',
    _AuthMode.mfa => 'أدخل الرمز المرسل إلى هاتفك لإتمام الدخول.',
  };

  String get _actionLabel => switch (_mode) {
    _AuthMode.courier => 'دخول المندوب',
    _AuthMode.login => 'دخول',
    _AuthMode.register => 'إنشاء حساب',
    _AuthMode.otp => 'تفعيل',
    _AuthMode.mfa => 'تحقق',
  };

  @override
  Widget build(BuildContext context) {
    final remaining = _challenge?.remaining();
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
            Text(
              _title,
              style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 5),
            Text(
              _description,
              style: const TextStyle(fontSize: 13, color: Color(0xFF65756D)),
            ),
            const SizedBox(height: 16),
            if (_mode == _AuthMode.courier) ...[
              TextField(
                controller: _username,
                textDirection: TextDirection.ltr,
                enabled: !_busy,
                decoration: const InputDecoration(labelText: 'اسم المستخدم'),
              ),
              const SizedBox(height: 10),
            ],
            if (_mode != _AuthMode.mfa && _mode != _AuthMode.courier) ...[
              TextField(
                controller: _phone,
                keyboardType: TextInputType.phone,
                textDirection: TextDirection.ltr,
                enabled: !_busy,
                decoration: const InputDecoration(labelText: 'رقم الهاتف'),
              ),
              const SizedBox(height: 10),
            ],
            if (_mode == _AuthMode.login || _mode == _AuthMode.register || _mode == _AuthMode.courier) ...[
              TextField(
                controller: _password,
                obscureText: true,
                textDirection: TextDirection.ltr,
                enabled: !_busy,
                decoration: const InputDecoration(labelText: 'كلمة المرور'),
              ),
            ],
            if (_mode == _AuthMode.otp || _mode == _AuthMode.mfa) ...[
              TextField(
                controller: _code,
                keyboardType: TextInputType.number,
                textDirection: TextDirection.ltr,
                enabled: !_busy,
                decoration: const InputDecoration(labelText: 'رمز التحقق'),
              ),
              if (remaining != null && remaining > Duration.zero) ...[
                const SizedBox(height: 7),
                Text(
                  'الرمز صالح لمدة ${remaining.inMinutes + 1} دقيقة تقريباً.',
                  style: const TextStyle(
                    fontSize: 12,
                    color: Color(0xFF7A6749),
                  ),
                ),
              ],
            ],
            if (_message != null) ...[
              const SizedBox(height: 10),
              Text(
                _message!,
                style: const TextStyle(
                  fontSize: 12,
                  color: Color(0xFF397056),
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
            if (_error != null) ...[
              const SizedBox(height: 10),
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
            const SizedBox(height: 16),
            FilledButton(
              onPressed: _busy ? null : _submit,
              child: _busy
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : Text(_actionLabel),
            ),
            if (_mode == _AuthMode.otp) ...[
              const SizedBox(height: 8),
              TextButton(
                onPressed: _busy ? null : _resend,
                child: const Text('إرسال رمز جديد'),
              ),
            ],
            const SizedBox(height: 6),
            Wrap(
              alignment: WrapAlignment.center,
              spacing: 8,
              children: [
                if (_mode != _AuthMode.login)
                  TextButton(
                    onPressed: _busy ? null : () => _switchMode(_AuthMode.login),
                    child: const Text('لدي حساب، دخول'),
                  ),
                if (_mode != _AuthMode.courier)
                  TextButton(
                    onPressed: _busy ? null : () => _switchMode(_AuthMode.courier),
                    child: const Text('دخول المندوب'),
                  ),
                if (_mode != _AuthMode.register && _mode != _AuthMode.courier)
                  TextButton(
                    onPressed: _busy ? null : () => _switchMode(_AuthMode.register),
                    child: const Text('حساب جديد'),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
