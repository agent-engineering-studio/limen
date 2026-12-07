"""Il laboratorio letto da fuori (#866, #879): REST e MCP in sola lettura.

Il container ``lab-api`` serve le stesse letture a tre lettori: la pagina
``#/laboratorio`` (attraverso l'API, che monta lo stesso router), gli
strumenti e gli agenti via REST, e i client MCP. Le azioni restano comandi
(``limen lab …``) e, con #880, del laboratorio stesso: qui non si scrive.
"""
