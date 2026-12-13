# Eren-Proxy
Learning more about networking and cyber by building and breaking my own TCP proxy

## The setup
2 VMs, one is the client and also runs a HTTP Server. The other is a Proxy that accepts requests from the client and simply forwards them to the HTTP server, waits for a response and forward the response back to the client.

## Goal
Can I build a forward proxy from scratch that can handle some/most of the basic networking security requirements that a real production proxy has - more importantly, what limitations or exploits will I be able to find in my own proxy and how can I fix them.
