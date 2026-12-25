import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

/// SOFRA premium palette — "Slow Food" warm bistro aesthetic.
class SofraColors {
  SofraColors._();
  // Backgrounds
  static const cream = Color(0xFFF5EFE6); // alabaster
  static const surface = Color(0xFFFFFCF6);
  static const surfaceAlt = Color(0xFFF0E7D8);
  // Brand
  static const forest = Color(0xFF2C4A3E); // deep sage
  static const forestLight = Color(0xFF3D6B5A);
  static const ochre = Color(0xFFC9973A); // aztec gold
  static const terracotta = Color(0xFFB5654A); // brown sugar
  static const ink = Color(0xFF2C1A0E); // zinnwaldite
  static const muted = Color(0xFF4A3A2F);
  static const border = Color(0xFFE3D9C8);
  static const success = Color(0xFF397056);
  static const danger = Color(0xFFB6493E);
}

class SofraTheme {
  SofraTheme._();

  static TextTheme _textTheme(String fontFamily) {
    final base = GoogleFonts.cairoTextTheme();
    return base.copyWith(
      displayLarge: GoogleFonts.cairo(
        fontSize: 40,
        fontWeight: FontWeight.w800,
        color: SofraColors.ink,
        height: 1.2,
      ),
      displayMedium: GoogleFonts.cairo(
        fontSize: 32,
        fontWeight: FontWeight.w800,
        color: SofraColors.ink,
        height: 1.25,
      ),
      headlineLarge: GoogleFonts.cairo(
        fontSize: 26,
        fontWeight: FontWeight.w700,
        color: SofraColors.ink,
        height: 1.3,
      ),
      headlineMedium: GoogleFonts.cairo(
        fontSize: 22,
        fontWeight: FontWeight.w700,
        color: SofraColors.ink,
        height: 1.3,
      ),
      titleLarge: GoogleFonts.cairo(
        fontSize: 18,
        fontWeight: FontWeight.w700,
        color: SofraColors.ink,
        height: 1.4,
      ),
      titleMedium: GoogleFonts.cairo(
        fontSize: 16,
        fontWeight: FontWeight.w600,
        color: SofraColors.ink,
        height: 1.4,
      ),
      bodyLarge: GoogleFonts.cairo(
        fontSize: 16,
        fontWeight: FontWeight.w400,
        color: SofraColors.ink,
        height: 1.7,
      ),
      bodyMedium: GoogleFonts.cairo(
        fontSize: 14,
        fontWeight: FontWeight.w400,
        color: SofraColors.ink,
        height: 1.7,
      ),
      bodySmall: GoogleFonts.cairo(
        fontSize: 12,
        fontWeight: FontWeight.w400,
        color: SofraColors.muted,
        height: 1.6,
      ),
      labelLarge: GoogleFonts.cairo(
        fontSize: 14,
        fontWeight: FontWeight.w700,
        color: SofraColors.surface,
        height: 1.4,
      ),
    );
  }

  static ThemeData light() {
    final scheme = ColorScheme.fromSeed(
      seedColor: SofraColors.forest,
      brightness: Brightness.light,
      surface: SofraColors.surface,
      primary: SofraColors.forest,
      secondary: SofraColors.ochre,
      tertiary: SofraColors.terracotta,
      error: SofraColors.danger,
    );
    return ThemeData(
      useMaterial3: true,
      colorScheme: scheme,
      scaffoldBackgroundColor: SofraColors.cream,
      textTheme: _textTheme('Cairo'),
      appBarTheme: const AppBarTheme(
        backgroundColor: Colors.transparent,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        scrolledUnderElevation: 0,
        iconTheme: IconThemeData(color: SofraColors.ink),
        titleTextStyle: TextStyle(
          fontFamily: 'Cairo',
          fontSize: 20,
          fontWeight: FontWeight.w700,
          color: SofraColors.ink,
        ),
      ),
      cardTheme: CardThemeData(
        color: SofraColors.surface,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(24),
          side: const BorderSide(color: SofraColors.border, width: 1),
        ),
        margin: EdgeInsets.zero,
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: SofraColors.surface,
        contentPadding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
        hintStyle: GoogleFonts.cairo(
          fontSize: 14,
          color: SofraColors.muted,
        ),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(28),
          borderSide: const BorderSide(color: SofraColors.border),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(28),
          borderSide: const BorderSide(color: SofraColors.border),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(28),
          borderSide: const BorderSide(color: SofraColors.forest, width: 1.5),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: SofraColors.forest,
          foregroundColor: SofraColors.surface,
          minimumSize: const Size(0, 52),
          padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 14),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(28),
          ),
          textStyle: GoogleFonts.cairo(
            fontSize: 15,
            fontWeight: FontWeight.w700,
          ),
          elevation: 0,
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: SofraColors.forest,
          minimumSize: const Size(0, 48),
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(28),
          ),
          side: const BorderSide(color: SofraColors.border),
          textStyle: GoogleFonts.cairo(
            fontSize: 14,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
      iconButtonTheme: IconButtonThemeData(
        style: IconButton.styleFrom(
          foregroundColor: SofraColors.ink,
        ),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: SofraColors.surface,
        indicatorColor: SofraColors.surfaceAlt,
        labelTextStyle: WidgetStateProperty.all(
          GoogleFonts.cairo(fontSize: 12, fontWeight: FontWeight.w600),
        ),
        iconTheme: WidgetStateProperty.resolveWith((states) {
          if (states.contains(WidgetState.selected)) {
            return const IconThemeData(color: SofraColors.forest);
          }
          return const IconThemeData(color: SofraColors.muted);
        }),
      ),
      dividerTheme: const DividerThemeData(
        color: SofraColors.border,
        thickness: 1,
        space: 1,
      ),
      snackBarTheme: SnackBarThemeData(
        backgroundColor: SofraColors.ink,
        contentTextStyle: GoogleFonts.cairo(
          color: SofraColors.surface,
          fontSize: 14,
        ),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
        ),
        behavior: SnackBarBehavior.floating,
      ),
    );
  }

  static ThemeData dark() {
    // Warm dark variant
    final scheme = ColorScheme.fromSeed(
      seedColor: SofraColors.forest,
      brightness: Brightness.dark,
      surface: const Color(0xFF1E1A14),
      primary: SofraColors.forestLight,
      secondary: SofraColors.ochre,
      tertiary: SofraColors.terracotta,
    );
    return ThemeData(
      useMaterial3: true,
      colorScheme: scheme,
      scaffoldBackgroundColor: const Color(0xFF17130E),
      textTheme: _textTheme('Cairo'),
    );
  }
}

/// Reusable premium decorations.
class SofraDecorations {
  SofraDecorations._();

  static BoxDecoration heroGradient = const BoxDecoration(
    gradient: LinearGradient(
      begin: Alignment.topLeft,
      end: Alignment.bottomRight,
      colors: [SofraColors.forest, SofraColors.forestLight],
    ),
  );

  static BoxDecoration warmCard = BoxDecoration(
    color: SofraColors.surface,
    borderRadius: BorderRadius.circular(24),
    border: Border.all(color: SofraColors.border),
    boxShadow: [
      BoxShadow(
        color: SofraColors.ink.withValues(alpha: 0.06),
        blurRadius: 24,
        offset: const Offset(0, 8),
      ),
    ],
  );

  static BoxDecoration glass = BoxDecoration(
    color: SofraColors.surface.withValues(alpha: 0.7),
    borderRadius: BorderRadius.circular(24),
    border: Border.all(color: SofraColors.border.withValues(alpha: 0.6)),
    boxShadow: [
      BoxShadow(
        color: SofraColors.ink.withValues(alpha: 0.04),
        blurRadius: 20,
        offset: const Offset(0, 6),
      ),
    ],
  );

  static List<BoxShadow> softShadow = [
    BoxShadow(
      color: SofraColors.ink.withValues(alpha: 0.08),
      blurRadius: 30,
      offset: const Offset(0, 12),
    ),
  ];
}

/// Premium spacing constants.
class SofraSpacing {
  SofraSpacing._();
  static const double xs = 4;
  static const double sm = 8;
  static const double md = 16;
  static const double lg = 24;
  static const double xl = 32;
  static const double xxl = 48;
}
