#!/usr/bin/python3.11
import sys, os, time
import requests
import json
import random
from cachetools import TTLCache

cache = TTLCache(maxsize=10000, ttl=60)
cache_long = TTLCache(maxsize=10000, ttl=600)
ttl_value = 86400
client_list = []
mem_file_path = '/var/log/pdns/backend.mem'


# def send_post(url, data):
#     """Call getNXTData API (data not sent - new_lines go via cron to insertNewLines)."""
#     cache_key = f"{url}"
#     if cache_key in cache:
#         return cache[cache_key]
#     try:
#         response = requests.post(url, json=data, timeout=5)
#         response.raise_for_status()
#         content_type = response.headers.get('Content-Type', '')
#         if 'application/json' not in content_type:
#             return {'data': []}
#         response_data = response.json()
#         cache[cache_key] = response_data
#         return response_data
#     except requests.exceptions.RequestException:
#         return {'data': []}
#     except (ValueError, json.JSONDecodeError):
#         return {'data': []}
def get_data(url):
    if url in cache:
        return cache[url]
    try:
        response = requests.get(url, timeout=10, allow_redirects=True, verify=False)
        response.raise_for_status()
        try:
            data = response.json()
        except (ValueError, json.JSONDecodeError):
            data = response.text
        cache[url] = data
        return data
    except Exception:
        return ''
# def fetch_data_from_api_long(url):
#     if url in cache_long:
#         return cache_long[url]
#     else:
#         response = scraper.get(url)
#         data = response.json()
#         cache_long[url] = data
#         return data

def decrypt_subdomain(sub_domain):
    if(len(sub_domain) >= 14):
        return str(int(sub_domain[9:-1]) - 1234)
    else:
        return sub_domain


class DNSLookup(object):
    """Handle PowerDNS pipe-backend domain name lookups."""
    ttl = 86400

    def __init__(self, query):
        try:
            url = 'http://172.110.220.100:8000/api/getUCSBackData'
            client_list = get_data(url) or {'data': []}
            
            (_type, qname, qclass, qtype, _id, ip , local_ip) = query
            self.has_result = False  # has a DNS query response
            self.results = []
            server = ''
            is_new_line = False
            qname_lower = qname.lower()
            dns_list = qname_lower.split("." , 1)
            if qname_lower[0] == '*':
                self.has_result = False
                return
            if len(dns_list) > 1:
                qname_clean = qname_lower.rstrip('.')
                if not isinstance(client_list, dict) or 'data' not in client_list:
                    return
                match = next((item for item in sorted(client_list['data'], key=lambda x: -len(x['domain']))
                    if qname_clean == item['domain'].lower() or qname_clean.endswith('.' + item['domain'].lower())), None)
                if not match:
                    return
                sub_domain = '' if qname_clean == match['domain'].lower() else qname_clean[:-len(match['domain'])-1]
                debug_log(f'sub_domain: {sub_domain}')
                sub_domain = decrypt_subdomain(sub_domain)
                if match:
                    allocated_lines = match.get('allocated_lines', [])
                    blackhole_nodes = match.get('blackhole_nodes', [])
                    if(sub_domain in allocated_lines):
                        server = random.choice(match['ucs_nodes']);
                    elif len(blackhole_nodes) > 0:
                        server = random.choice(blackhole_nodes)
                        is_new_line = True if sub_domain != '' else False
                    else:
                        server = match['original_ip']
                    if qtype == 'A' or qtype == 'ANY' :
                        if is_new_line:
                            append_to_mem(str(match['client_id']), sub_domain)
                        self.results.append( 'DATA\t%s\t%s\tA\t%d\t-1\t%s' % (qname, qclass, ttl_value, server) )
                        self.has_result = True
                    elif qtype == 'SOA':
                        self.results.append('DATA\t%s\t%s\t%s\t3600\t-1\tns1.contact-recruiter.com\tadmin.coronaserver.com\t2014032110\t10800\t3600\t604800\t360044'% (qname, qclass, qtype))
                        self.has_result = True
        except Exception as e:
            debug_log(f'Error in DNSLookup: {e}')
    def str_result(self):
        """return string result suitable for pipe-backend output to PowerDNS."""
        if self.has_result:
            return '\n'.join(self.results)
        else:
            return ''

class Logger(object):
    def __init__(self):
        pid = os.getpid()
        self.logfile = '/var/log/pdns/backend.log'
        """self.logfile = '/tmp/backend-%d.log' % pid"""

    def write(self, msg):
        logline = '%s|%s\n' % (time.asctime(), msg)
        f = open(self.logfile, 'a')
        f.write(logline)
        f.close()

def debug_log(msg):
    logger.write(msg)

def append_to_mem(client_id, sub_domain):
    """Append one line - O_APPEND is atomic for small writes, no lock needed. Fast."""
    if not sub_domain:
        return
    try:
        with open(mem_file_path, 'a') as f:
            f.write(f"{client_id}\t{sub_domain}\n")
            f.flush()
    except Exception as e:
        debug_log(f'Error appending to mem file: {e}')

def read_mem():
    """Read mem file - supports both formats: legacy JSON or append-only lines."""
    try:
        if os.path.exists(mem_file_path):
            with open(mem_file_path, 'r') as f:
                first = f.readline()
                if not first or not first.strip():
                    return {}
                # Legacy: single JSON line
                if first.strip().startswith('{'):
                    return json.loads(first)
                # Append-only: client_id\tsub_domain per line
                result = {}
                for line in [first] + f.readlines():
                    line = line.strip()
                    if line and '\t' in line:
                        cid, sub = line.split('\t', 1)
                        if cid not in result:
                            result[cid] = []
                        if sub not in result[cid]:
                            result[cid].append(sub)
                return result
    except Exception:
        pass
    return {}


class PowerDNSbackend(object):
    """The main PowerDNS pipe backend process."""

    def __init__(self, filein, fileout):
        """initialise and run PowerDNS pipe backend process."""
        self.filein = filein
        self.fileout = fileout

        self._process_requests()   # main program loop

    def _process_requests(self):
        """main program loop"""
        first_time = True
        while 1:
            rawline = self.filein.readline()
            if rawline == '':
                debug_log('EOF')
                return  # EOF detected
            line = rawline.rstrip()

            # debug_log('received from pdns:%s' % line)

            if first_time:
                if line == 'HELO\t2':
                    self._fprint('OK\tPython backend firing up')
                else:
                    self._fprint('FAIL')
                    # debug_log('HELO input not received - execution aborted')
                    rawline = self.filein.readline()  # as per docs - read another line before aborting
                    # debug_log('calling sys.exit()')
                    sys.exit(1)
                first_time = False
            else:
                query = line.split('\t')
                if len(query) != 7:
                    self._fprint('LOG\tPowerDNS sent unparseable line')
                    self._fprint('FAIL')
                else:
                    # debug_log('Performing DNSLookup(%s)' % repr(query))
                    lookup = DNSLookup(query)
                    if lookup.has_result:
                        pdns_result = lookup.str_result()
                        self._fprint(pdns_result)
                        # debug_log('DNSLookup result(%s)' % pdns_result)
                    self._fprint('END')

    def _fprint(self, message):
        """Print the given message with newline and flushing."""
        self.fileout.write(message + '\n')
        self.fileout.flush()
        # debug_log('sent to pdns:%s' % message)

if __name__ == '__main__':
    logger = Logger()
    infile = sys.stdin
    outfile = sys.stdout
    # ttl_value = requests.get('http://master.host-palace.net/stream_cdn/get_ttl_for_stream_cdn').json()
    ttl_value = 60
    # debug_log('ttl_value ' + str(ttl_value))
    try:
        PowerDNSbackend(infile, outfile)
    except:
        # debug_log('execution failure:' + str(sys.exc_info()[0]))
        raise

