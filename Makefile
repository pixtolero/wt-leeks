PREFIX ?= /usr
DESTDIR ?=

APP_ID    = io.github.pixtolero.WTLeaksTracker
BIN_NAME  = wt-leak-tracker
APP       = wt_leak_tracker.py
DESKTOP   = $(APP_ID).desktop
ICON      = icons/$(APP_ID).svg

BINDIR    = $(DESTDIR)$(PREFIX)/bin
APPSDIR   = $(DESTDIR)$(PREFIX)/share/applications
ICONDIR   = $(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps
DOCDIR    = $(DESTDIR)$(PREFIX)/share/doc/$(BIN_NAME)

.PHONY: install uninstall check test clean

install: check
	install -Dm755 $(APP) $(BINDIR)/$(BIN_NAME)
	install -Dm644 $(DESKTOP) $(APPSDIR)/$(DESKTOP)
	install -Dm644 $(ICON) $(ICONDIR)/$(APP_ID).svg
	install -Dm644 LICENSE $(DOCDIR)/LICENSE
	install -Dm644 README.md $(DOCDIR)/README.md

uninstall:
	rm -f $(BINDIR)/$(BIN_NAME)
	rm -f $(APPSDIR)/$(DESKTOP)
	rm -f $(ICONDIR)/$(APP_ID).svg
	rm -rf $(DOCDIR)

check:
	python3 -m py_compile $(APP)

test:
	python3 -m unittest discover -s tests -v

clean:
	rm -rf __pycache__ tests/__pycache__
