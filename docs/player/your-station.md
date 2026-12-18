# Get your station into Station Player

Run a radio station and want people to hear it in Station Player? There
are three ways in, and they work together: listeners can add it by its
link, it can be found in Discover, and, with Station Server, it can say
what's on.

## Anyone can add it by its link

Every station can be added by hand. In Station Player, on the
**Stations** page, paste the link under **Add a station by its link**,
press **Test** to hear that it plays, then **Add**.

The link is the address of the stream itself: the one your SHOUTcast or
Icecast server, or your streaming host, gives out. A `.pls` or `.m3u`
file that points to the stream works too: Station Player opens it and
plays what's inside. A web page with a player on it doesn't work.

So put the stream link on your website, where listeners can copy it:
it works in Station Player and in most other radio apps.

## Be found in Discover

Discover's globe, its search, and the rows of best liked News and talk,
Music and Sport stations on Home all come from
[Radio Browser](https://www.radio-browser.info), a free directory of
stations that anyone can add to, used by many radio apps. To be found
there, add your station at
[radio-browser.info/add](https://www.radio-browser.info/add).

What you fill in there decides where it shows in Station Player. Check
it all before you add it: Radio Browser has no way to change a station
once it's there.

| On Radio Browser | In Station Player |
|---|---|
| **Name** | What it's called, and what search finds |
| **Stream link** | What plays: the same link as above |
| **Logo** (favicon: a PNG or JPEG) | Its picture in Discover's lists, on the listener's Stations page and in the bar when it plays. **Find logos** fetches it for stations added by link too, by matching the stream link |
| **Country** | Search by country, and the rows on Home and Discover, which are the best liked stations in the listener's own country |
| **Tags** | *news* or *talk* puts it in News and talk. *sport* puts it in Sport: add it beside the sport itself (*sport, rugby*), as Sport looks for a few words only (*sport*, *football*, *soccer*, *cricket*, *racing*). Anything else is Music, where genres (*house*, *jungle*, *jazz*) are what the genre buttons and the globe's Music genres find |
| **Location** (latitude and longitude) | A dot on the globe. Without it, the station is still in search and Home's rows, but not on the globe |

Then:

- **Use the same stream link on your website and on Radio Browser.**
  That's how a station added by hand finds its logo.
- **Keep it working.** Radio Browser checks every station's stream from
  time to time, and Station Player leaves out stations whose last check
  failed. If your stream moves, add the station again with its new link:
  the old one's checks fail, so Station Player stops showing it.
- **Ask listeners to vote for it on Radio Browser.** Home's rows and the
  globe show the best liked stations first, by those votes. Search can
  also sort by most played, which counts how often people listen.

## Say what's on (with Station Server)

If [Station Server](../server/index.md) puts your station on air, it
can tell Station Player what's on now, what's next and what's just
played, before anyone presses play.

1. In Station Server, set up **Settings › Website**. It publishes what
   each station is playing to a small website of its own on GitHub Pages
   (free): the tab takes you through it, with a GitHub repository and a
   token.
2. Under each station there, **For Station Player's What's on box**
   gives an address, with **Copy**.
3. Give that address to your listeners with your stream link. In
   Station Player, the pencil on your station › **What's on**. The
   station's widget address, the one your website shows, works there
   too.

Your station then shows what's on, and the next song shows in the bar at
the bottom. The logo you give in Station Server comes with it, so
listeners who haven't given your station a logo get yours. For a
station that Station Server streams from its own computer (Edit ›
Server › This computer), **Find logo** in Station Player gets it
straight from there too.

## Home's hand-picked stations

**Rebirth exclusives** on Home, and the stations that the globe's
**Sport** switch always shows, are picked by hand. To suggest yours,
[open an issue on GitHub](https://github.com/raby/station-studio/issues/new)
with its name, its stream link and what it plays.
