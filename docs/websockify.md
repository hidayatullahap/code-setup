1. Install the packages on the server
    sudo apt-get update
    sudo apt-get install -y tigervnc-standalone-server openbox novnc websockify dbus-x11
  If your server uses a local SOCKS5 proxy (for example 127.0.0.1:40000), pass it to apt-get using socks5h://:

    sudo apt-get -o Acquire::http::Proxy="socks5h://127.0.0.1:40000" -o Acquire::https::Proxy="socks5h://127.0.0.1:40000" update
    sudo apt-get -o Acquire::http::Proxy="socks5h://127.0.0.1:40000" -o Acquire::https::Proxy="socks5h://127.0.0.1:40000" install -y
    tigervnc-standalone-server openbox novnc websockify dbus-x11

  2. Install Firefox (if you do not have a browser yet)
    sudo apt-get install -y libgtk-3-0t64 libdbus-glib-1-2 libasound2t64 libxt6t64 libx11-xcb1 libpci3 fonts-dejavu-core
    curl -fsSL "https://download.mozilla.org/?product=firefox-latest-ssl&os=linux64&lang=en-US" -o /tmp/firefox.tar.xz
    sudo tar -xf /tmp/firefox.tar.xz -C /opt
    sudo ln -sf /opt/firefox/firefox /usr/local/bin/firefox
    rm -f /tmp/firefox.tar.xz

  3. Configure the VNC startup script
    mkdir -p ~/.vnc
    cat << 'EOF' > ~/.vnc/xstartup
    #!/bin/sh
    unset SESSION_MANAGER
    unset DBUS_SESSION_BUS_ADDRESS
    openbox-session &
    sleep 1
    exec firefox
    EOF
    chmod +x ~/.vnc/xstartup

  4. Start VNC and noVNC (websockify) on the server

  These commands listen only on 127.0.0.1 (local access only) so the desktop stays private:

    tigervncserver :1 -geometry 1280x800 -depth 24 -localhost yes -SecurityTypes None
    websockify --web=/usr/share/novnc 127.0.0.1:6080 127.0.0.1:5901 &

  5. Connect from your computer

  Run this in a terminal on your own computer to forward port 6080 over SSH (a secure remote connection):

    ssh -L 6080:127.0.0.1:6080 <user>@<server-ip>

  Then open this address in your computer's web browser and click Connect:

    http://localhost:6080/vnc.html

  6. Stop VNC and websockify when done

  Run this on the server:

    tigervncserver -kill :1
    pkill websockify
