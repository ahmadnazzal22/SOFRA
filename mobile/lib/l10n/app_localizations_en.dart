// ignore: unused_import
import 'package:intl/intl.dart' as intl;

import 'app_localizations.dart';

// ignore_for_file: type=lint

/// The translations for English (`en`).
class AppLocalizationsEn extends AppLocalizations {
  AppLocalizationsEn([String locale = 'en']) : super(locale);

  @override
  String get appTitle => 'SOFRA';

  @override
  String get appTagline => 'Order your way';

  @override
  String get welcomeTitle => 'Welcome to SOFRA';

  @override
  String get welcomeSubtitle => 'An AI-first food marketplace';

  @override
  String get getStarted => 'Get started';

  @override
  String get login => 'Log in';

  @override
  String get register => 'Create account';

  @override
  String get phone => 'Phone number';

  @override
  String get password => 'Password';

  @override
  String get verifyPhone => 'Verify phone number';

  @override
  String get otpCode => 'Verification code';

  @override
  String get sendCode => 'Send code';

  @override
  String get resendCode => 'Resend code';

  @override
  String get confirm => 'Confirm';

  @override
  String get cancel => 'Cancel';

  @override
  String get save => 'Save';

  @override
  String get logout => 'Log out';

  @override
  String get profile => 'Profile';

  @override
  String get settings => 'Settings';

  @override
  String get language => 'Language';

  @override
  String get arabic => 'Arabic';

  @override
  String get english => 'English';

  @override
  String get orderHistory => 'Order history';

  @override
  String get cart => 'Cart';

  @override
  String get chat => 'Chat';

  @override
  String get home => 'Home';

  @override
  String get location => 'Location';

  @override
  String get selectLocation => 'Select your location';

  @override
  String get movePin => 'Move the pin';

  @override
  String get useMyLocation => 'Use my location';

  @override
  String get permissionDenied => 'Permission denied';

  @override
  String get locationUnavailable => 'Location unavailable';

  @override
  String get emptyState => 'No data yet';

  @override
  String get errorState => 'Something went wrong. Try again.';

  @override
  String get offlineState => 'You are offline. Check your connection.';

  @override
  String get loading => 'Loading…';

  @override
  String get retry => 'Retry';

  @override
  String get noResults => 'No matching results.';

  @override
  String get draftOrder => 'Draft order';

  @override
  String get estimatedTotal => 'Estimated item total';

  @override
  String get addToDraft => 'Add';

  @override
  String get availableNow => 'Available now';

  @override
  String get unavailableNow => 'Currently unavailable';

  @override
  String get quantity => 'Quantity';

  @override
  String get speak => 'Speak reply';

  @override
  String get stopSpeaking => 'Stop speaking';

  @override
  String get listen => 'Talk to SOFRA';

  @override
  String get stopListening => 'Stop listening';

  @override
  String get searchHint => 'Type or say what you want';

  @override
  String get restaurant => 'Restaurant';

  @override
  String get menu => 'Menu';

  @override
  String get itemDetails => 'Item details';

  @override
  String get orderStatus => 'Order status';

  @override
  String get orderHistoryEmpty => 'No previous orders.';

  @override
  String get welcomeOnboarding1 => 'Find your meal the way you want';

  @override
  String get welcomeOnboarding2 => 'Talk, type, or ask the assistant';

  @override
  String get welcomeOnboarding3 => 'Track your order end to end';

  @override
  String get skip => 'Skip';

  @override
  String get next => 'Next';

  @override
  String get done => 'Done';

  @override
  String get invalidPhoneOrPassword => 'Invalid phone number or password.';

  @override
  String get registrationSuccess => 'Verification code sent.';

  @override
  String get phoneVerified => 'Phone number verified.';

  @override
  String get verifyPhoneSubtitle =>
      'Enter the 6-digit code sent to your phone.';

  @override
  String get invalidOrExpiredCode =>
      'The verification code is invalid or expired.';

  @override
  String get codeResent => 'A new code has been sent.';

  @override
  String get authRateLimited => 'Too many attempts. Please try again shortly.';

  @override
  String get authNetworkError =>
      'Could not reach the service. Check your connection and try again.';

  @override
  String get authUnexpectedError => 'Something went wrong. Please try again.';

  @override
  String get sessionExpired =>
      'Your session has expired. Please sign in again.';

  @override
  String get passwordTooShort => 'Password must be at least 12 characters.';

  @override
  String get invalidPhone => 'Enter a valid phone number.';

  @override
  String get mfaTitle => 'Two-factor authentication';

  @override
  String get mfaSubtitle =>
      'Enter the 6-digit code from your authenticator app.';

  @override
  String nearbyBranches(int count) {
    return 'Nearby branches: $count';
  }

  @override
  String get locationNoBranches => 'No branches deliver to this area yet.';

  @override
  String get locationServicesDisabled => 'Location services are turned off.';

  @override
  String get locationSearching => 'Finding your location…';

  @override
  String get tapMapToChoose => 'Tap the map to set your delivery point.';

  @override
  String get noBranchesOnMap => 'No branches are mapped yet.';

  @override
  String get tilesUnconfigured => 'Map tiles are not configured in this build.';

  @override
  String get cartTitle => 'Your cart';

  @override
  String get cartEmpty => 'Your cart is empty';

  @override
  String get cartEmptyHint => 'Add dishes from search to start a new order.';

  @override
  String get cartClear => 'Clear cart';

  @override
  String get cartReviewHint => 'Review quantities, then continue to checkout.';

  @override
  String get continueToCheckout => 'Continue to checkout';

  @override
  String get checkoutTitle => 'Checkout';

  @override
  String get checkoutSubtitle =>
      'Enter your delivery address and payment method.';

  @override
  String get deliveryAddress => 'Delivery address';

  @override
  String get deliveryAddressHint => 'City, street, building number';

  @override
  String get orderNote => 'Note for the restaurant';

  @override
  String get contactPhone => 'Contact phone';

  @override
  String get paymentMethod => 'Payment method';

  @override
  String get cashOnDelivery => 'Cash on delivery';

  @override
  String get cardPayment => 'Card';

  @override
  String get placeOrder => 'Place order';

  @override
  String get placingOrder => 'Placing your order…';

  @override
  String get quoteFailed =>
      'Couldn\'t calculate delivery. Check the location and try again.';

  @override
  String get locationFetching => 'Finding your location…';

  @override
  String get locationRequired =>
      'Your location is required to place the order.';

  @override
  String get locationRetry => 'Try location again';

  @override
  String get subtotalLabel => 'Subtotal';

  @override
  String get deliveryFeeLabel => 'Delivery fee';

  @override
  String get totalLabel => 'Total';

  @override
  String get estimatedDistance => 'Distance';

  @override
  String get orderPlacedTitle => 'Order received';

  @override
  String get orderPlacedBody => 'Track the order and delivery from here.';

  @override
  String get trackOrder => 'Track order';

  @override
  String get backToOrders => 'All orders';

  @override
  String get ordersTitle => 'My orders';

  @override
  String get ordersEmpty => 'No orders yet';

  @override
  String get ordersEmptyHint =>
      'Your orders will appear here after your first checkout.';

  @override
  String get ordersRefresh => 'Refresh orders';

  @override
  String get orderStatusLabel => 'Order status';

  @override
  String get deliveryStatusLabel => 'Delivery status';

  @override
  String get courierLabel => 'Courier';

  @override
  String get noCourierYet => 'No courier assigned yet.';

  @override
  String get lastUpdated => 'Last updated';

  @override
  String get paymentTitle => 'Complete card payment';

  @override
  String get paymentSubtitle =>
      'Open the secure payment page, then return to check the result.';

  @override
  String get openPaymentPage => 'Copy payment link';

  @override
  String get paymentLinkCopied => 'Payment link copied.';

  @override
  String get checkPayment => 'I\'ve paid — check status';

  @override
  String get paymentPending => 'Waiting for payment confirmation.';

  @override
  String get paymentPaid => 'Payment received.';

  @override
  String get paymentFailed => 'Payment did not complete. You can try again.';

  @override
  String get paymentCheckFailed =>
      'Couldn\'t check the payment status. Try again.';

  @override
  String get paymentStatusUnpaid => 'Unpaid';

  @override
  String get paymentStatusPending => 'Payment pending';

  @override
  String get paymentStatusPaid => 'Paid';

  @override
  String get paymentStatusFailed => 'Payment failed';

  @override
  String get paymentStatusRefunded => 'Refunded';

  @override
  String get statusPending => 'Pending';

  @override
  String get statusAccepted => 'Accepted';

  @override
  String get statusPreparing => 'Preparing';

  @override
  String get statusReady => 'Ready';

  @override
  String get statusOutForDelivery => 'Out for delivery';

  @override
  String get statusDelivered => 'Delivered';

  @override
  String get statusRejected => 'Rejected';

  @override
  String get statusCancelled => 'Cancelled';

  @override
  String get statusAssigned => 'Courier assigned';

  @override
  String get statusPickedUp => 'Picked up';

  @override
  String get statusHeadingToCustomer => 'On the way to you';

  @override
  String get statusFailed => 'Delivery failed';

  @override
  String get orderErrorNetwork =>
      'Couldn\'t reach the service. Check your connection.';

  @override
  String get orderErrorSession => 'Your session expired. Sign in again.';

  @override
  String get orderErrorConflict => 'The order changed. Refresh and try again.';

  @override
  String get orderErrorGeneric => 'Couldn\'t complete that. Please try again.';

  @override
  String get loginRequiredForOrders => 'Sign in to view orders and check out.';

  @override
  String get paymentStatusLabel => 'Payment status';

  @override
  String get deliveriesTitle => 'Deliveries';

  @override
  String get refresh => 'Refresh';

  @override
  String get tabOffers => 'Offers';

  @override
  String get tabActive => 'Active';

  @override
  String get noOffers => 'No offers right now.';

  @override
  String get noActiveDelivery => 'No active delivery.';

  @override
  String get acceptOffer => 'Accept';

  @override
  String get declineOffer => 'Decline';

  @override
  String cashOnDeliveryAmount(String amount, String currency) {
    return '$amount $currency · cash on delivery';
  }

  @override
  String notePrefix(String note) {
    return 'Note: $note';
  }

  @override
  String get offerTaken => 'This offer is no longer available.';

  @override
  String get courierProfileInactive => 'Your courier profile is not active.';

  @override
  String get noConnectionRetry => 'No connection. Try again.';

  @override
  String get deliveriesLoadFailed => 'Deliveries could not be loaded.';

  @override
  String get noCourierProfile =>
      'No courier profile is linked to this account yet. Ask the restaurant to register you as a courier.';

  @override
  String get deliveryTitle => 'Delivery';

  @override
  String collectAmount(String amount, String currency) {
    return 'Collect $amount $currency on delivery';
  }

  @override
  String statusPrefix(String status) {
    return 'Status: $status';
  }

  @override
  String lastPosition(String latitude, String longitude) {
    return 'Last position $latitude, $longitude';
  }

  @override
  String get liveTrackingOn => 'Live tracking is on';

  @override
  String get positionNotUpdated => 'Not updated recently';

  @override
  String get sendLocationNow => 'Send location now';

  @override
  String get shareLocationNow => 'Share my location now';

  @override
  String get startToRestaurant => 'Start heading to restaurant';

  @override
  String get iPickedUp => 'I picked up the order';

  @override
  String get startToCustomer => 'Start heading to customer';

  @override
  String get deliveredCollectCash => 'Delivered — collect cash';

  @override
  String get reportProblem => 'Report a problem';

  @override
  String get confirmDelivery => 'Confirm delivery';

  @override
  String get receivedBy => 'Received by';

  @override
  String get receivedByHint => 'Name of the person who took the order';

  @override
  String get noteOptional => 'Note (optional)';

  @override
  String get deliveredNoteHint => 'e.g. left with the building guard';

  @override
  String collectedCash(String amount, String currency) {
    return 'Collect $amount $currency in cash.';
  }

  @override
  String get whatHappened => 'What happened?';

  @override
  String get problemHint => 'e.g. customer unreachable, address wrong';

  @override
  String get report => 'Report';

  @override
  String get turnOnLocation =>
      'Turn on location services to share your position.';

  @override
  String get locationBlocked =>
      'Location permission is blocked. Enable it in system settings.';

  @override
  String get locationPermissionRequired =>
      'Location permission is required to share your position.';

  @override
  String get gpsTimeout =>
      'Could not get a GPS fix in time. Move to open sky and retry.';

  @override
  String get locationSendFailed => 'The location could not be sent.';

  @override
  String get locationShared => 'Location shared.';

  @override
  String get locationSharedApprox => 'Location shared (approximate fix).';

  @override
  String get deliveryChangedElsewhere =>
      'This delivery changed on another device. Refresh the job.';

  @override
  String get notAssignedToYou => 'You are not assigned to this delivery.';

  @override
  String get statusChangeRejected => 'The status change was rejected.';

  @override
  String get statusNotChangedOffline =>
      'No connection. The status was not changed.';

  @override
  String get statusUpdateFailed => 'The status could not be updated.';

  @override
  String orderLabel(String orderId) {
    return 'Order $orderId';
  }

  @override
  String get deliveredSuccess => 'Delivered successfully.';

  @override
  String get continueLabel => 'Continue';

  @override
  String get deliveryOffer => 'Delivery offer';

  @override
  String get proofRecorded => 'Proof of delivery recorded.';

  @override
  String get proofFailed => 'Proof of delivery could not be recorded.';
}
