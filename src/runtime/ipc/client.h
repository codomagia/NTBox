#ifndef NTBOX_CLIENT_H
#define NTBOX_CLIENT_H
#include "protocol.h"
/* Return value is transport status. On success response.magic is operation status.
 * A timeout after sending a request may mean the operation already executed.
 * Never blindly retry mutations. One deadline covers connection and I/O. */
unsigned nb_request(const wchar_t *pipe,const unsigned char session[32],
                    const nb_message *request,nb_message *response,unsigned timeout_ms);
unsigned nb_session_from_environment(unsigned char session[32]);
#endif
