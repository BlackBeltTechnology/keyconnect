# Static board (named exception)

Exception (b) of the frontend-mockup-loop: the desktop view (`client/ui/js/app.js`) is plain JavaScript template
strings, not mountable components, and the repo has no `mockSite` build config. Like the other boards in
`mockups/`, this one uses the shipped CSS copied from `client/ui/styles` and `client/ui/vendor`, and redraws the
markup the shipped `app.js` renders today for each Current pane.

Change: `openspec/changes/desktop-remember-servers`. Open `index.html`; `?theme=light|contrast` sets the theme.
