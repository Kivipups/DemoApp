import os
import sqlite3
import sys
from datetime import datetime

from PyQt6 import uic
from PyQt6.QtCore import Qt
from PyQt6.QtGui import (
    QColor,
    QDoubleValidator,
    QFont,
    QIcon,
    QIntValidator,
    QPainter,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def get_resource_path(rel_path: str) -> str:
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, rel_path)
    return os.path.join(BASE_DIR, rel_path)


def get_data_path(rel_path: str) -> str:
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = BASE_DIR
    return os.path.join(base, rel_path)


DB_PATH = get_data_path("obuv.db")
SQL_PATH = get_resource_path("obuv.db.sql")
MEDIA_DIR = get_data_path("media")
PLACEHOLDER = get_resource_path(os.path.join("media", "picture.png"))

DATE_FORMAT = "%d.%m.%Y"
MAX_W = 300
MAX_H = 200

ROLE_ADMIN = 1
ROLE_MANAGER = 2
ROLE_USER = 3
ROLE_GUEST = 0


class OrderItemDialog(QDialog):
    """Диалог выбора размера и количества при заказе товара из каталога."""

    def __init__(self, parent, sizes_info, default_price):
        super().__init__(parent)
        self.setWindowTitle("Выбор размера и количества")
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Размер:"))
        self.size_cb = QComboBox()
        for sid, sval, qty in sizes_info:
            self.size_cb.addItem(f"Размер {sval} (доступно {qty} шт.)", (sid, qty))
        layout.addWidget(self.size_cb)

        layout.addWidget(QLabel("Количество:"))
        self.qty_spin = QSpinBox()
        self.qty_spin.setMinimum(1)
        max_qty = sizes_info[0][2] if sizes_info else 1
        self.qty_spin.setMaximum(max_qty)
        self.size_cb.currentIndexChanged.connect(self._update_max)
        layout.addWidget(self.qty_spin)

        layout.addWidget(QLabel("Цена за единицу:"))
        self.price_le = QLineEdit(str(default_price))
        layout.addWidget(self.price_le)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _update_max(self):
        data = self.size_cb.currentData()
        if data:
            self.qty_spin.setMaximum(data[1])
            if self.qty_spin.value() > data[1]:
                self.qty_spin.setValue(data[1])

    def result_data(self):
        sid, _ = self.size_cb.currentData()
        price = float(self.price_le.text().replace(",", "."))
        return sid, self.qty_spin.value(), price


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        uic.loadUi(get_resource_path("main.ui"), self)

        self.setWindowTitle("Чудо Обувь — Авторизация")

        icon_path = get_resource_path("Icon.png")
        if os.path.isfile(icon_path):
            self.setWindowIcon(QIcon(icon_path))
            self._set_logo(icon_path)

        self._ensure_db()
        self._ensure_placeholder()

        self.user_id = None
        self.role_id = ROLE_GUEST
        self.user_fio = ""

        self._all_goods = []
        self._categories = []
        self._manufacturers = []

        self._tovar_open = False
        self._current_tovar_id = None
        self._photo_path = None
        self._new_photo_abs = None

        self._all_orders = []
        self._current_order_id = None
        self._draft_items = []
        self._is_editing_existing = False

        self.tovar_price_le.setValidator(QDoubleValidator(0.0, 1e9, 2, self))
        self.tovar_in_stock_le.setValidator(QIntValidator(0, 1_000_000, self))
        self.current_discount_le.setValidator(QIntValidator(0, 100, self))
        self.qty_le.setValidator(QIntValidator(1, 1_000_000, self))
        self.price_le.setValidator(QDoubleValidator(0.0, 1e9, 2, self))
        self.order_number_le.setValidator(QIntValidator(1, 1_000_000, self))

        self.try_to_auth_btn.clicked.connect(self._try_auth)
        self.login_le.returnPressed.connect(self._try_auth)
        self.guest_btn.clicked.connect(self._login_as_guest)

        self.logout_btn.clicked.connect(self._logout)
        self.catalog_btn.clicked.connect(self._open_catalog)
        self.orders_btn.clicked.connect(self._open_orders)

        self.catalog_back_btn.clicked.connect(self._logout)
        self.add_tovar_btn.clicked.connect(self._open_tovar_add)
        self.search_le.textChanged.connect(self._apply_catalog_filters)
        self.category_filter_cb.currentIndexChanged.connect(self._apply_catalog_filters)
        self.manufacturer_filter_cb.currentIndexChanged.connect(self._apply_catalog_filters)
        self.sort_in_stock_cb.currentIndexChanged.connect(self._apply_catalog_filters)

        self.load_photo_btn.clicked.connect(self._choose_photo)
        self.save_tovar_btn.clicked.connect(self._save_tovar)
        self.remove_tovar_btn.clicked.connect(self._remove_tovar)
        self.tovar_back_btn.clicked.connect(self._back_to_catalog)

        self.category_cb.currentIndexChanged.connect(self._reload_subcategories)

        self.orders_back_btn.clicked.connect(self._open_catalog)
        self.add_order_btn.clicked.connect(self._open_zakaz_add)

        self.product_cb.currentIndexChanged.connect(self._reload_sizes_for_product)
        self.add_item_btn.clicked.connect(self._add_item_to_draft)
        self.remove_item_btn.clicked.connect(self._remove_item_from_draft)
        self.save_zakaz_btn.clicked.connect(self._save_zakaz)
        self.delete_zakaz_btn.clicked.connect(self._remove_zakaz)
        self.zakaz_back_btn.clicked.connect(self._back_to_orders)

        self._load_tovar_combos()
        self._load_zakaz_combos()

        self._show_auth_page()

    def _set_logo(self, icon_path: str):
        """Логотип без искажения пропорций и цвета, по центру 90×90."""
        logo_pix = QPixmap(icon_path)
        if logo_pix.isNull():
            return
        scaled = logo_pix.scaled(
            90,
            90,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        canvas = QPixmap(90, 90)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        x = (90 - scaled.width()) // 2
        y = (90 - scaled.height()) // 2
        painter.drawPixmap(x, y, scaled)
        painter.end()
        self.logo_lbl.setPixmap(canvas)

    @staticmethod
    def _ensure_db():
        if os.path.isfile(DB_PATH):
            return
        if os.path.isfile(SQL_PATH):
            with sqlite3.connect(DB_PATH) as conn:
                with open(SQL_PATH, "r", encoding="utf-8") as f:
                    conn.executescript(f.read())

    @staticmethod
    def _ensure_placeholder():
        os.makedirs(MEDIA_DIR, exist_ok=True)
        target = os.path.join(MEDIA_DIR, "picture.png")
        if os.path.isfile(target) or os.path.isfile(PLACEHOLDER):
            return
        pix = QPixmap(300, 200)
        pix.fill(QColor("#FFFFFF"))
        painter = QPainter(pix)
        painter.setPen(QColor("#70B2AF"))
        painter.setFont(QFont("Calibri", 16))
        painter.drawRect(0, 0, 299, 199)
        painter.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "Нет фото")
        painter.end()
        pix.save(target)

    @staticmethod
    def _get_conn():
        conn = sqlite3.connect(DB_PATH)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # ------------------------------------------------------------------
    # Авторизация (без пароля)
    # ------------------------------------------------------------------
    def _show_auth_page(self):
        self.setWindowTitle("Чудо Обувь — Авторизация")
        self.user_id = None
        self.role_id = ROLE_GUEST
        self.user_fio = ""
        self.login_le.clear()
        self.auth_error_lbl.setText("")
        self.auth_error_lbl.setStyleSheet("")
        self._update_header(False, ROLE_GUEST, "")
        self.stackedWidget.setCurrentWidget(self.page_auth)

    def _try_auth(self):
        login = self.login_le.text().strip()
        if not login:
            self._show_auth_message("Введите логин.", True)
            return
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute(
                    "SELECT id_users, role_id, FIO FROM users WHERE login=?",
                    (login,),
                )
                row = cur.fetchone()
        except sqlite3.Error as e:
            self._show_auth_message(f"Ошибка БД: {e}", True)
            return
        if not row:
            self._show_auth_message("Пользователь с таким логином не найден.", True)
            return
        user_id, role_id, fio = row
        self.user_id = user_id
        self.role_id = role_id
        self.user_fio = fio
        self._show_auth_message("Пользователь найден в базе данных", False)
        self._update_header(True, role_id, fio)
        self._open_catalog()

    def _login_as_guest(self):
        self.user_id = None
        self.role_id = ROLE_GUEST
        self.user_fio = ""
        self._update_header(False, ROLE_GUEST, "")
        self._open_catalog()

    def _logout(self):
        self._tovar_open = False
        self._current_tovar_id = None
        self._current_order_id = None
        self._draft_items = []
        self._show_auth_page()

    def _show_auth_message(self, text: str, error: bool):
        color = "red" if error else "green"
        self.auth_error_lbl.setStyleSheet(f"color: {color};")
        self.auth_error_lbl.setText(text)

    def _update_header(self, logged_in: bool, role_id: int, fio: str):
        self.fio_lbl.setText(fio)
        self.fio_lbl.setVisible(logged_in and bool(fio))
        self.logout_btn.setVisible(logged_in)
        self.orders_btn.setVisible(logged_in)
        self.catalog_btn.setVisible(True)

    # ------------------------------------------------------------------
    # Каталог
    # ------------------------------------------------------------------
    def _open_catalog(self):
        self.setWindowTitle("Чудо Обувь — Каталог товаров")
        self._tovar_open = False
        self._current_tovar_id = None

        can_filter = self.role_id in (ROLE_ADMIN, ROLE_MANAGER, ROLE_USER)
        self.search_le.setVisible(can_filter)
        self.category_filter_cb.setVisible(can_filter)
        self.manufacturer_filter_cb.setVisible(can_filter)
        self.sort_in_stock_cb.setVisible(can_filter)
        self.add_tovar_btn.setVisible(self.role_id == ROLE_ADMIN)

        if can_filter:
            self._init_catalog_filters()

        self._reload_catalog()
        self.stackedWidget.setCurrentWidget(self.page_catalog)

    def _init_catalog_filters(self):
        self.category_filter_cb.blockSignals(True)
        self.category_filter_cb.clear()
        self.category_filter_cb.addItem("Все категории", None)
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute("SELECT id_categories, name_categories FROM categories ORDER BY name_categories")
                self._categories = cur.fetchall()
        except sqlite3.Error:
            self._categories = []
        for cid, cname in self._categories:
            self.category_filter_cb.addItem(cname, cid)
        self.category_filter_cb.blockSignals(False)

        self.manufacturer_filter_cb.blockSignals(True)
        self.manufacturer_filter_cb.clear()
        self.manufacturer_filter_cb.addItem("Все производители", None)
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute("SELECT id_manufacturers, name_manufacturers FROM manufacturers ORDER BY name_manufacturers")
                self._manufacturers = cur.fetchall()
        except sqlite3.Error:
            self._manufacturers = []
        for mid, mname in self._manufacturers:
            self.manufacturer_filter_cb.addItem(mname, mid)
        self.manufacturer_filter_cb.blockSignals(False)

        self.sort_in_stock_cb.blockSignals(True)
        self.sort_in_stock_cb.clear()
        self.sort_in_stock_cb.addItem("Без сортировки", None)
        self.sort_in_stock_cb.addItem("По остатку (возр.)", "asc")
        self.sort_in_stock_cb.addItem("По остатку (убыв.)", "desc")
        self.sort_in_stock_cb.blockSignals(False)

    def _reload_catalog(self):
        query = """
            SELECT p.id_products, p.name, p.description, p.composition,
                   p.image, p.price, p.current_discount,
                   c.name_categories, sc.name_subcategories,
                   m.name_manufacturers,
                   COALESCE(SUM(si.quantity), 0) AS total_stock,
                   COALESCE(GROUP_CONCAT(s.size_value || ' (' || si.quantity || ' шт.)', ', '), '') AS sizes_info,
                   p.category_id, p.manufacturer_id
            FROM products p
            LEFT JOIN categories c ON c.id_categories = p.category_id
            LEFT JOIN subcategories sc ON sc.id_subcategories = p.subcategory_id
            LEFT JOIN manufacturers m ON m.id_manufacturers = p.manufacturer_id
            LEFT JOIN stock_items si ON si.product_id = p.id_products
            LEFT JOIN sizes s ON s.id_sizes = si.size_id
            GROUP BY p.id_products
            ORDER BY p.id_products
        """
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute(query)
                self._all_goods = cur.fetchall()
        except sqlite3.Error:
            self._all_goods = []
        self._apply_catalog_filters()

    def _apply_catalog_filters(self):
        rows = list(self._all_goods)

        if self.role_id in (ROLE_ADMIN, ROLE_MANAGER, ROLE_USER):
            text = self.search_le.text().strip().lower()
            cat_id = self.category_filter_cb.currentData()
            man_id = self.manufacturer_filter_cb.currentData()
            sort_mode = self.sort_in_stock_cb.currentData()

            if cat_id is not None:
                rows = [r for r in rows if r[12] == cat_id]
            if man_id is not None:
                rows = [r for r in rows if r[13] == man_id]

            if text:
                words = text.split()

                def match(row):
                    haystack = " ".join(
                        str(x).lower()
                        for x in (row[1], row[2], row[3], row[7], row[8], row[9])
                        if x
                    )
                    return all(w in haystack for w in words)

                rows = [r for r in rows if match(r)]

            if sort_mode == "asc":
                rows.sort(key=lambda r: r[10])
            elif sort_mode == "desc":
                rows.sort(key=lambda r: r[10], reverse=True)

        self._render_catalog(rows)

    @staticmethod
    def _clear_layout(layout):
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget() if item else None
            if w is not None:
                w.deleteLater()

    def _render_catalog(self, rows):
        self._clear_layout(self.catalog_scroll_layout)
        for row in rows:
            self.catalog_scroll_layout.addWidget(self._build_goods_card(row))
        if not rows:
            self.catalog_scroll_layout.addStretch(0)

    def _build_goods_card(self, row) -> QFrame:
        (
            pid, name, desc, composition, image, price, discount,
            category, subcategory, manufacturer, total_stock, sizes_info,
            _cid, _mid
        ) = row

        card = QFrame(self.catalog_scroll_contents)
        card.setObjectName("itemCard")
        card.setFrameShape(QFrame.Shape.Box)
        card.setFrameShadow(QFrame.Shadow.Raised)
        layout = QHBoxLayout(card)

        photo_lbl = QLabel(card)
        photo_lbl.setMinimumSize(150, 150)
        photo_lbl.setMaximumSize(150, 150)
        photo_lbl.setFrameShape(QFrame.Shape.Box)
        photo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        photo_lbl.setStyleSheet(
            "background-color: #FFFFFF; border: 1px solid #70B2AF;"
        )
        pix = QPixmap(self._resolve_photo(image))
        if pix.isNull():
            photo_lbl.setText("Нет фото")
        else:
            photo_lbl.setPixmap(
                pix.scaled(
                    150,
                    150,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        layout.addWidget(photo_lbl)

        text_frame = QFrame(card)
        text_frame.setObjectName("itemTextFrame")
        text_frame.setFrameShape(QFrame.Shape.Box)
        text_frame.setFrameShadow(QFrame.Shadow.Plain)
        text_layout = QVBoxLayout(text_frame)

        title = QLabel(f"{category or ''} | {subcategory or ''} | {name or ''}", text_frame)
        f = QFont("Calibri", 12)
        f.setBold(True)
        title.setFont(f)
        title.setWordWrap(True)
        text_layout.addWidget(title)

        for line in (
            f"Описание товара: {desc or ''}",
            f"Производитель: {manufacturer or ''}",
            f"Состав: {composition or ''}",
            f"Цена: {float(price or 0):.2f} руб.",
            f"Доступные размеры: {sizes_info or 'нет в наличии'}",
            f"Количество на складе: {total_stock}",
        ):
            lbl = QLabel(line, text_frame)
            lbl.setWordWrap(True)
            text_layout.addWidget(lbl)

        layout.addWidget(text_frame)

        right_layout = QVBoxLayout()
        if self.role_id in (ROLE_ADMIN, ROLE_MANAGER, ROLE_USER) and total_stock > 0:
            order_btn = QPushButton("В заказ", card)
            order_btn.setMinimumWidth(130)
            order_btn.setStyleSheet(
                "QPushButton { background-color: #70B2AF; border: none; "
                "border-radius: 8px; padding: 8px 14px; color: #000000; "
                "font-weight: bold; } "
                "QPushButton:hover { background-color: #5a9c99; }"
            )
            order_btn.clicked.connect(
                lambda checked=False, product_id=pid: self._start_order_from_product(product_id)
            )
            right_layout.addWidget(order_btn)

        right_layout.addStretch()
        layout.addLayout(right_layout)

        if total_stock <= 3:
            card.setStyleSheet(
                "QFrame#itemCard { background-color: #ff8080; "
                "border: 1px solid #70B2AF; border-radius: 6px; } "
                "QFrame#itemTextFrame { background-color: transparent; border: none; } "
                "QLabel { background-color: transparent; color: #000000; }"
            )
        else:
            card.setStyleSheet(
                "QFrame#itemCard { background-color: #D2F6E7; "
                "border: 1px solid #70B2AF; border-radius: 6px; } "
                "QFrame#itemTextFrame { background-color: transparent; border: none; } "
                "QLabel { background-color: transparent; color: #000000; }"
            )

        card.setProperty("products_id", pid)
        card.mouseDoubleClickEvent = (
            lambda event, product_id=pid: self._on_product_double_click(product_id)
        )
        return card

    def _on_product_double_click(self, products_id: int):
        if self.role_id == ROLE_ADMIN:
            self._open_tovar_edit(products_id)

    def _start_order_from_product(self, products_id: int):
        if self.role_id not in (ROLE_ADMIN, ROLE_MANAGER, ROLE_USER):
            return
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute("SELECT price FROM products WHERE id_products=?", (products_id,))
                prow = cur.fetchone()
                if not prow:
                    return
                price = float(prow[0])
                cur.execute(
                    """SELECT si.size_id, s.size_value, si.quantity
                       FROM stock_items si
                       JOIN sizes s ON s.id_sizes = si.size_id
                       WHERE si.product_id=? AND si.quantity > 0
                       ORDER BY s.size_value""",
                    (products_id,),
                )
                sizes_info = cur.fetchall()
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Ошибка БД", f"Не удалось получить остатки: {e}")
            return

        if not sizes_info:
            QMessageBox.warning(self, "Нет в наличии", "Для этого товара нет доступных размеров.")
            return

        dlg = OrderItemDialog(self, sizes_info, price)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        size_id, qty, unit_price = dlg.result_data()
        self._open_zakaz_add(prefill=(products_id, size_id, qty, unit_price))

    @staticmethod
    def _resolve_photo(image):
        if image:
            for candidate in (
                os.path.join(MEDIA_DIR, image),
                get_resource_path(os.path.join("media", image)),
            ):
                if os.path.isfile(candidate):
                    return candidate
        for ph in (os.path.join(MEDIA_DIR, "picture.png"), PLACEHOLDER):
            if os.path.isfile(ph):
                return ph
        return PLACEHOLDER

    # ------------------------------------------------------------------
    # Форма товара (только администратор)
    # ------------------------------------------------------------------
    def _load_tovar_combos(self):
        self.category_cb.clear()
        self.proizv_cb.clear()
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute("SELECT id_categories, name_categories FROM categories ORDER BY name_categories")
                for cid, cname in cur.fetchall():
                    self.category_cb.addItem(cname, cid)
                cur.execute("SELECT id_manufacturers, name_manufacturers FROM manufacturers ORDER BY name_manufacturers")
                for mid, mname in cur.fetchall():
                    self.proizv_cb.addItem(mname, mid)
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Ошибка БД", f"Не удалось загрузить справочники: {e}")
        self._reload_subcategories()

    def _reload_subcategories(self):
        self.subcategory_cb.clear()
        cat_id = self.category_cb.currentData()
        if cat_id is None:
            return
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute(
                    "SELECT id_subcategories, name_subcategories FROM subcategories "
                    "WHERE category_id=? ORDER BY name_subcategories",
                    (cat_id,),
                )
                for sid, sname in cur.fetchall():
                    self.subcategory_cb.addItem(sname, sid)
        except sqlite3.Error:
            pass

    def _open_tovar_add(self):
        if self.role_id != ROLE_ADMIN:
            return
        if self._tovar_open:
            self.stackedWidget.setCurrentWidget(self.page_tovar)
            return

        self.setWindowTitle("Чудо Обувь — Добавление товара")
        self._current_tovar_id = None
        self._tovar_open = True
        self._new_photo_abs = None
        self._photo_path = None

        self.tovar_title_lbl.setText("Добавление товара")
        self.tovar_name_le.clear()
        self.tovar_description_le.clear()
        self.composition_le.clear()
        self.tovar_price_le.clear()
        self.tovar_in_stock_le.clear()
        self.current_discount_le.clear()
        self.id_tovar_le.clear()
        self.id_tovar_le.setVisible(False)

        if self.category_cb.count() > 0:
            self.category_cb.setCurrentIndex(0)
        self._reload_subcategories()
        if self.proizv_cb.count() > 0:
            self.proizv_cb.setCurrentIndex(0)

        self.remove_tovar_btn.setVisible(False)
        self._show_photo(self._resolve_photo(None))
        self.stackedWidget.setCurrentWidget(self.page_tovar)

    def _open_tovar_edit(self, products_id: int):
        if self.role_id != ROLE_ADMIN:
            return
        if self._tovar_open:
            self.stackedWidget.setCurrentWidget(self.page_tovar)
            return

        self.setWindowTitle("Чудо Обувь — Редактирование товара")
        self._current_tovar_id = products_id
        self._tovar_open = True
        self._new_photo_abs = None
        self._photo_path = None

        self.tovar_title_lbl.setText("Редактирование товара")
        self.id_tovar_le.setVisible(True)
        self.id_tovar_le.setReadOnly(True)
        self.id_tovar_le.setText(str(products_id))
        self.remove_tovar_btn.setVisible(True)

        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute(
                    """SELECT name, description, composition, category_id,
                              subcategory_id, manufacturer_id, price,
                              current_discount, image
                       FROM products WHERE id_products=?""",
                    (products_id,),
                )
                row = cur.fetchone()
                cur.execute(
                    "SELECT COALESCE(SUM(quantity),0) FROM stock_items WHERE product_id=?",
                    (products_id,),
                )
                total_stock = cur.fetchone()[0]
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Ошибка БД", f"Не удалось загрузить товар: {e}")
            return

        if not row:
            QMessageBox.warning(self, "Не найдено", "Товар не найден в базе данных.")
            return

        name, desc, composition, cat_id, subcat_id, man_id, price, discount, image = row

        self.tovar_name_le.setText(name or "")
        self.tovar_description_le.setText(desc or "")
        self.composition_le.setText(composition or "")
        self.tovar_price_le.setText(str(price))
        self.tovar_in_stock_le.setText(str(total_stock))
        self.current_discount_le.setText(str(discount or 0))

        self._select_combo_data(self.category_cb, cat_id)
        self._reload_subcategories()
        self._select_combo_data(self.subcategory_cb, subcat_id)
        self._select_combo_data(self.proizv_cb, man_id)

        self._photo_path = image
        self._show_photo(self._resolve_photo(image))
        self.stackedWidget.setCurrentWidget(self.page_tovar)

    @staticmethod
    def _select_combo_data(combo, value):
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _show_photo(self, abs_path):
        pix = QPixmap(abs_path)
        if pix.isNull():
            self.photo_lbl.setPixmap(QPixmap())
            self.photo_lbl.setText("Нет фото")
            return
        self.photo_lbl.setText("")
        self.photo_lbl.setPixmap(
            pix.scaled(
                self.photo_lbl.width(),
                self.photo_lbl.height(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _choose_photo(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите изображение",
            MEDIA_DIR,
            "Изображения (*.png *.jpg *.jpeg *.bmp)",
        )
        if not path:
            return
        pix = QPixmap(path)
        if pix.isNull():
            QMessageBox.warning(self, "Ошибка", "Не удалось открыть изображение.")
            return
        if pix.width() > MAX_W or pix.height() > MAX_H:
            pix = pix.scaled(
                MAX_W,
                MAX_H,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        os.makedirs(MEDIA_DIR, exist_ok=True)
        base = os.path.basename(path)
        prefix = f"goods_{self._current_tovar_id}" if self._current_tovar_id else "goods_new"
        new_name = f"{prefix}_{base}"
        new_abs = os.path.join(MEDIA_DIR, new_name)
        if not pix.save(new_abs):
            QMessageBox.warning(self, "Ошибка", "Не удалось сохранить изображение.")
            return
        self._new_photo_abs = new_abs
        self._photo_path = new_name
        self._show_photo(new_abs)

    def _save_tovar(self):
        name = self.tovar_name_le.text().strip()
        desc = self.tovar_description_le.text().strip()
        composition = self.composition_le.text().strip()
        price_text = self.tovar_price_le.text().strip().replace(",", ".")
        stock_text = self.tovar_in_stock_le.text().strip()
        discount_text = self.current_discount_le.text().strip()

        if not name:
            QMessageBox.warning(self, "Ошибка", "Введите наименование товара.")
            return
        try:
            price = float(price_text)
            if price < 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Ошибка", "Цена должна быть неотрицательным числом.")
            return
        try:
            in_stock = int(stock_text)
            if in_stock < 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Ошибка", "Количество не может быть отрицательным.")
            return
        try:
            discount = int(discount_text) if discount_text else 0
            if discount < 0 or discount > 100:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Ошибка", "Скидка должна быть целым числом от 0 до 100.")
            return

        cat_id = self.category_cb.currentData()
        subcat_id = self.subcategory_cb.currentData()
        man_id = self.proizv_cb.currentData()
        if None in (cat_id, subcat_id, man_id):
            QMessageBox.warning(self, "Ошибка", "Выберите категорию, подкатегорию и производителя.")
            return

        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                if self._current_tovar_id is None:
                    cur.execute(
                        """INSERT INTO products
                           (name, category_id, subcategory_id, manufacturer_id,
                            description, composition, image, price, current_discount)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (name, cat_id, subcat_id, man_id, desc, composition, self._photo_path, price, discount),
                    )
                    pid = cur.lastrowid
                else:
                    pid = self._current_tovar_id
                    if self._new_photo_abs is not None:
                        cur.execute("SELECT image FROM products WHERE id_products=?", (pid,))
                        old_row = cur.fetchone()
                        if old_row and old_row[0]:
                            old_abs = os.path.join(MEDIA_DIR, old_row[0])
                            if os.path.isfile(old_abs) and os.path.abspath(old_abs) != os.path.abspath(self._new_photo_abs):
                                try:
                                    os.remove(old_abs)
                                except OSError:
                                    pass
                    cur.execute(
                        """UPDATE products SET
                             name=?, category_id=?, subcategory_id=?, manufacturer_id=?,
                             description=?, composition=?, image=?, price=?, current_discount=?
                           WHERE id_products=?""",
                        (name, cat_id, subcat_id, man_id, desc, composition, self._photo_path, price, discount, pid),
                    )

                cur.execute("DELETE FROM stock_items WHERE product_id=?", (pid,))
                cur.execute("SELECT id_sizes FROM sizes WHERE size_value=37")
                sz = cur.fetchone()
                size_id = sz[0] if sz else 1
                cur.execute(
                    "INSERT INTO stock_items (product_id, size_id, quantity) VALUES (?,?,?)",
                    (pid, size_id, in_stock),
                )
                conn.commit()
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Ошибка БД", f"Не удалось сохранить товар: {e}")
            return

        self._tovar_open = False
        self._current_tovar_id = None
        self._open_catalog()

    def _remove_tovar(self):
        if self._current_tovar_id is None:
            return
        pid = self._current_tovar_id
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute("SELECT 1 FROM order_items WHERE product_id=?", (pid,))
                used = cur.fetchone() is not None
                if used:
                    QMessageBox.warning(
                        self,
                        "Удаление запрещено",
                        "Товар присутствует в заказах, удалить его нельзя.",
                    )
                    return
                cur.execute("SELECT image FROM products WHERE id_products=?", (pid,))
                row = cur.fetchone()
                image = row[0] if row else None
                answer = QMessageBox.question(
                    self,
                    "Подтверждение",
                    "Удалить товар? Действие необратимо.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                cur.execute("DELETE FROM products WHERE id_products=?", (pid,))
                conn.commit()
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Ошибка БД", f"Не удалось удалить товар: {e}")
            return

        if image:
            old_abs = os.path.join(MEDIA_DIR, image)
            if os.path.isfile(old_abs) and os.path.abspath(old_abs) != os.path.abspath(self._resolve_photo(None)):
                try:
                    os.remove(old_abs)
                except OSError:
                    pass

        self._tovar_open = False
        self._current_tovar_id = None
        self._open_catalog()

    def _back_to_catalog(self):
        self._tovar_open = False
        self._current_tovar_id = None
        self._open_catalog()

    # ------------------------------------------------------------------
    # Заказы
    # ------------------------------------------------------------------
    def _open_orders(self):
        if self.role_id == ROLE_GUEST:
            return
        self.setWindowTitle("Чудо Обувь — Заказы")
        self._current_order_id = None
        self.add_order_btn.setVisible(self.role_id in (ROLE_ADMIN, ROLE_MANAGER, ROLE_USER))
        self._reload_orders()
        self.stackedWidget.setCurrentWidget(self.page_orders)

    def _reload_orders(self):
        query = """
            SELECT o.id_orders, o.order_number, o.order_date, u.FIO,
                   GROUP_CONCAT(
                       p.name || ' (размер ' || s.size_value || '), ' ||
                       oi.quantity || ' шт. x ' || oi.price_per_unit || ' руб.',
                       '; '
                   ) AS items_text,
                   SUM(oi.quantity * oi.price_per_unit) AS total_sum
            FROM orders o
            LEFT JOIN users u ON u.id_users = o.user_id
            LEFT JOIN order_items oi ON oi.order_id = o.id_orders
            LEFT JOIN products p ON p.id_products = oi.product_id
            LEFT JOIN sizes s ON s.id_sizes = oi.size_id
            GROUP BY o.id_orders
            ORDER BY o.order_number
        """
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute(query)
                self._all_orders = cur.fetchall()
        except sqlite3.Error:
            self._all_orders = []
        self._render_orders(self._all_orders)

    def _render_orders(self, rows):
        self._clear_layout(self.orders_scroll_layout)
        for row in rows:
            self.orders_scroll_layout.addWidget(self._build_order_card(row))
        if not rows:
            self.orders_scroll_layout.addStretch(0)

    def _build_order_card(self, row) -> QFrame:
        oid, number, odate, fio, items_text, total_sum = row
        card = QFrame(self.orders_scroll_contents)
        card.setObjectName("itemCard")
        card.setFrameShape(QFrame.Shape.Box)
        card.setFrameShadow(QFrame.Shadow.Raised)
        card.setStyleSheet(
            "QFrame#itemCard { background-color: #D2F6E7; "
            "border: 1px solid #70B2AF; border-radius: 6px; } "
            "QLabel { background-color: transparent; color: #000000; }"
        )
        layout = QHBoxLayout(card)

        text_frame = QFrame(card)
        text_frame.setFrameShape(QFrame.Shape.Box)
        text_frame.setFrameShadow(QFrame.Shadow.Plain)
        v = QVBoxLayout(text_frame)

        title = QLabel(f"Заказ №{number} от {self._fmt_date_display(odate)}", text_frame)
        f = QFont("Calibri", 12)
        f.setBold(True)
        title.setFont(f)
        title.setWordWrap(True)
        v.addWidget(title)

        v.addWidget(QLabel(f"ФИО клиента: {fio or ''}", text_frame))
        v.addWidget(QLabel(f"Состав заказа: {items_text or ''}", text_frame))
        v.addWidget(QLabel(f"Итоговая сумма: {total_sum or 0:.2f} руб.", text_frame))
        layout.addWidget(text_frame)

        card.setProperty("order_id", oid)
        card.mouseDoubleClickEvent = (
            lambda event, order_id=oid: self._open_zakaz_edit(order_id)
        )
        return card

    @staticmethod
    def _fmt_date_display(value):
        if not value:
            return ""
        text = str(value).strip()
        if len(text) >= 10 and text[4] == "-" and text[7] == "-":
            text = text[:10]
        for fmt in ("%Y-%m-%d", DATE_FORMAT):
            try:
                return datetime.strptime(text, fmt).strftime(DATE_FORMAT)
            except ValueError:
                continue
        return str(value)

    @staticmethod
    def _parse_date_iso(text: str) -> str:
        text = text.strip()
        for fmt in (DATE_FORMAT, "%Y-%m-%d"):
            candidate = text[:10] if fmt == "%Y-%m-%d" else text
            try:
                return datetime.strptime(candidate, fmt).date().isoformat()
            except ValueError:
                continue
        raise ValueError("invalid date")

    def _load_zakaz_combos(self):
        self.FIO_user_cb.clear()
        self.product_cb.clear()

        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute("SELECT id_users, FIO FROM users ORDER BY FIO")
                for uid, fio in cur.fetchall():
                    self.FIO_user_cb.addItem(fio, uid)

                cur.execute("SELECT id_products, name FROM products ORDER BY name")
                for pid, name in cur.fetchall():
                    self.product_cb.addItem(name, pid)
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Ошибка БД", f"Не удалось загрузить справочники: {e}")

    def _reload_sizes_for_product(self):
        self.size_cb.clear()
        pid = self.product_cb.currentData()
        if pid is None:
            return
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute("SELECT price FROM products WHERE id_products=?", (pid,))
                prow = cur.fetchone()
                if prow:
                    self.price_le.setText(str(prow[0]))
                cur.execute(
                    """SELECT si.size_id, s.size_value, si.quantity
                       FROM stock_items si
                       JOIN sizes s ON s.id_sizes = si.size_id
                       WHERE si.product_id=? AND si.quantity > 0
                       ORDER BY s.size_value""",
                    (pid,),
                )
                for sid, sval, qty in cur.fetchall():
                    self.size_cb.addItem(f"{sval} (дост. {qty})", (sid, qty))
        except sqlite3.Error:
            pass

    def _open_zakaz_add(self, prefill=None):
        if self.role_id not in (ROLE_ADMIN, ROLE_MANAGER, ROLE_USER):
            return
        self.setWindowTitle("Чудо Обувь — Добавление заказа")
        self._current_order_id = None
        self._is_editing_existing = False
        self._draft_items = []
        self.zakaz_title_lbl.setText("Добавление заказа")

        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute("SELECT COALESCE(MAX(order_number), 0) + 1 FROM orders")
                next_num = cur.fetchone()[0]
        except sqlite3.Error:
            next_num = 1
        self.order_number_le.setText(str(next_num))
        self.date_order_le.setText(datetime.now().strftime(DATE_FORMAT))
        self.qty_le.setText("1")

        if self.role_id == ROLE_USER and self.user_id is not None:
            self._select_combo_data(self.FIO_user_cb, self.user_id)
            self.FIO_user_cb.setEnabled(False)
        else:
            self.FIO_user_cb.setEnabled(True)
            if self.FIO_user_cb.count() > 0:
                self.FIO_user_cb.setCurrentIndex(0)

        if self.product_cb.count() > 0:
            self.product_cb.setCurrentIndex(0)
        self._reload_sizes_for_product()

        self._set_order_form_editable(True)
        self.delete_zakaz_btn.setVisible(False)

        if prefill:
            pid, sid, qty, price = prefill
            self._select_combo_data(self.product_cb, pid)
            self._reload_sizes_for_product()
            self._select_combo_data(self.size_cb, sid)
            self.qty_le.setText(str(qty))
            self.price_le.setText(str(price))
            self._add_item_to_draft()

        self._refresh_order_items_list()
        self.stackedWidget.setCurrentWidget(self.page_zakaz)

    def _open_zakaz_edit(self, order_id: int):
        if self.role_id not in (ROLE_ADMIN, ROLE_MANAGER, ROLE_USER):
            return
        self.setWindowTitle("Чудо Обувь — Заказ")
        self._current_order_id = order_id
        self._is_editing_existing = True
        self.zakaz_title_lbl.setText("Просмотр/редактирование заказа")
        self._draft_items = []

        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute(
                    "SELECT order_number, order_date, user_id FROM orders WHERE id_orders=?",
                    (order_id,),
                )
                row = cur.fetchone()
                cur.execute(
                    """SELECT oi.product_id, p.name, oi.size_id, s.size_value,
                              oi.quantity, oi.price_per_unit
                       FROM order_items oi
                       JOIN products p ON p.id_products = oi.product_id
                       JOIN sizes s ON s.id_sizes = oi.size_id
                       WHERE oi.order_id=?""",
                    (order_id,),
                )
                items = cur.fetchall()
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Ошибка БД", f"Не удалось загрузить заказ: {e}")
            return

        if not row:
            QMessageBox.warning(self, "Не найдено", "Заказ не найден в базе данных.")
            return

        number, odate, user_id = row
        self.order_number_le.setText(str(number))
        self.date_order_le.setText(self._fmt_date_display(odate))
        self._select_combo_data(self.FIO_user_cb, user_id)

        for pid, pname, sid, sval, qty, price in items:
            self._draft_items.append({
                "product_id": pid,
                "product_name": pname,
                "size_id": sid,
                "size_val": sval,
                "qty": qty,
                "price": float(price),
            })

        self._refresh_order_items_list()

        if self.role_id == ROLE_ADMIN:
            self._set_order_form_editable(True)
            self.save_zakaz_btn.setVisible(True)
            self.delete_zakaz_btn.setVisible(True)
            self.FIO_user_cb.setEnabled(True)
        elif self.role_id == ROLE_MANAGER:
            self._set_order_form_editable(False)
            self.save_zakaz_btn.setVisible(False)
            self.delete_zakaz_btn.setVisible(True)
        else:
            self._set_order_form_editable(False)
            self.save_zakaz_btn.setVisible(False)
            self.delete_zakaz_btn.setVisible(False)

        self.stackedWidget.setCurrentWidget(self.page_zakaz)

    def _set_order_form_editable(self, editable: bool):
        for w in (
            self.order_number_le,
            self.date_order_le,
            self.product_cb,
            self.size_cb,
            self.qty_le,
            self.price_le,
            self.add_item_btn,
            self.remove_item_btn,
        ):
            w.setEnabled(editable)
        self.save_zakaz_btn.setVisible(editable)

    def _add_item_to_draft(self):
        pid = self.product_cb.currentData()
        sdata = self.size_cb.currentData()
        qty_text = self.qty_le.text().strip()
        price_text = self.price_le.text().strip().replace(",", ".")

        if pid is None or sdata is None:
            QMessageBox.warning(self, "Ошибка", "Выберите товар и размер.")
            return
        sid, max_qty = sdata
        try:
            qty = int(qty_text)
            if qty <= 0 or qty > max_qty:
                raise ValueError
        except ValueError:
            QMessageBox.warning(
                self,
                "Ошибка",
                f"Количество должно быть от 1 до {max_qty}.",
            )
            return
        try:
            price = float(price_text)
            if price < 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Ошибка", "Некорректная цена.")
            return

        pname = self.product_cb.currentText()
        sval = self.size_cb.currentText().split(" ")[0]
        self._draft_items.append({
            "product_id": pid,
            "product_name": pname,
            "size_id": sid,
            "size_val": sval,
            "qty": qty,
            "price": price,
        })
        self._refresh_order_items_list()

    def _remove_item_from_draft(self):
        row = self.order_items_list.currentRow()
        if row < 0 or row >= len(self._draft_items):
            return
        self._draft_items.pop(row)
        self._refresh_order_items_list()

    def _refresh_order_items_list(self):
        self.order_items_list.clear()
        total = 0.0
        for item in self._draft_items:
            line_sum = item["qty"] * item["price"]
            total += line_sum
            text = (
                f"{item['product_name']} | Размер {item['size_val']} | "
                f"{item['qty']} шт. × {item['price']:.2f} = {line_sum:.2f} руб."
            )
            self.order_items_list.addItem(QListWidgetItem(text))
        self.order_total_lbl.setText(f"Итого: {total:.2f} руб.")

    def _save_zakaz(self):
        number_text = self.order_number_le.text().strip()
        date_text = self.date_order_le.text().strip()

        if not number_text:
            QMessageBox.warning(self, "Ошибка", "Введите номер заказа.")
            return
        try:
            number = int(number_text)
            if number <= 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Ошибка", "Номер заказа должен быть положительным целым.")
            return
        try:
            date_iso = self._parse_date_iso(date_text)
        except ValueError:
            QMessageBox.warning(self, "Ошибка", "Дата заказа должна быть в формате ДД.ММ.ГГГГ.")
            return

        if self.role_id == ROLE_USER:
            user_id = self.user_id
        else:
            user_id = self.FIO_user_cb.currentData()
        if user_id is None:
            QMessageBox.warning(self, "Ошибка", "Выберите клиента.")
            return

        if not self._draft_items:
            QMessageBox.warning(self, "Ошибка", "Добавьте хотя бы одну товарную позицию.")
            return

        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                if self._current_order_id is None:
                    cur.execute(
                        "INSERT INTO orders (order_number, order_date, user_id) VALUES (?,?,?)",
                        (number, date_iso, user_id),
                    )
                    oid = cur.lastrowid
                else:
                    oid = self._current_order_id
                    cur.execute(
                        "UPDATE orders SET order_number=?, order_date=?, user_id=? WHERE id_orders=?",
                        (number, date_iso, user_id, oid),
                    )
                    cur.execute("DELETE FROM order_items WHERE order_id=?", (oid,))
                for item in self._draft_items:
                    cur.execute(
                        """INSERT INTO order_items
                           (order_id, product_id, size_id, quantity, price_per_unit)
                           VALUES (?,?,?,?,?)""",
                        (oid, item["product_id"], item["size_id"], item["qty"], item["price"]),
                    )
                conn.commit()
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Ошибка БД", f"Не удалось сохранить заказ: {e}")
            return

        self._current_order_id = None
        self._draft_items = []
        self._open_orders()

    def _remove_zakaz(self):
        if self._current_order_id is None:
            return
        if self.role_id not in (ROLE_ADMIN, ROLE_MANAGER):
            return
        answer = QMessageBox.question(
            self,
            "Подтверждение",
            "Удалить заказ? Действие необратимо.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            with self._get_conn() as conn:
                cur = conn.cursor()
                cur.execute("DELETE FROM orders WHERE id_orders=?", (self._current_order_id,))
                conn.commit()
        except sqlite3.Error as e:
            QMessageBox.critical(self, "Ошибка БД", f"Не удалось удалить заказ: {e}")
            return
        self._current_order_id = None
        self._open_orders()

    def _back_to_orders(self):
        self._current_order_id = None
        self._draft_items = []
        self._open_orders()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Calibri", 12))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()