PREFIX ?= /usr
DESTDIR ?=

APP_ID    = io.github.pixtolero.WTLeaksTracker
BIN_NAME  = wt-leak-tracker
APP       = wt_leak_tracker.py
PKG       = wt_leaks_tracker
DESKTOP   = $(APP_ID).desktop
ICON      = icons/$(APP_ID).svg

BINDIR    = $(DESTDIR)$(PREFIX)/bin
LIBDIR    = $(DESTDIR)$(PREFIX)/share/wt-leaks-tracker
APPSDIR   = $(DESTDIR)$(PREFIX)/share/applications
ICONDIR   = $(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps
DOCDIR    = $(DESTDIR)$(PREFIX)/share/doc/$(BIN_NAME)

.PHONY: install uninstall check lint typecheck test coverage clean

install: check
	install -d $(LIBDIR)/$(PKG)/locales
	install -d $(LIBDIR)/$(PKG)/ui
	install -m644 $(PKG)/*.py $(LIBDIR)/$(PKG)/
	install -m644 $(PKG)/ui/*.py $(LIBDIR)/$(PKG)/ui/
	install -m644 $(PKG)/locales/*.json $(LIBDIR)/$(PKG)/locales/
	install -Dm755 $(APP) $(BINDIR)/$(BIN_NAME)
	install -Dm644 $(DESKTOP) $(APPSDIR)/$(DESKTOP)
	install -Dm644 $(ICON) $(ICONDIR)/$(APP_ID).svg
	install -Dm644 LICENSE $(DOCDIR)/LICENSE
	install -Dm644 README.md $(DOCDIR)/README.md

uninstall:
	rm -f $(BINDIR)/$(BIN_NAME)
	rm -f $(APPSDIR)/$(DESKTOP)
	rm -f $(ICONDIR)/$(APP_ID).svg
	rm -rf $(LIBDIR)
	rm -rf $(DOCDIR)

check:
	python3 -m py_compile $(APP) $(PKG)/*.py $(PKG)/ui/*.py

lint:
	ruff check $(PKG) $(APP) tests

typecheck:
	mypy $(PKG)

test:
	python3 -m unittest discover -s tests -v

coverage:
	pytest --cov=wt_leaks_tracker --cov-report=term-missing tests

clean:
	rm -rf __pycache__ tests/__pycache__ $(PKG)/__pycache__ .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage
