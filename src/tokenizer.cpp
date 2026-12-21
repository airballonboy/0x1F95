#include "tokenizer.h"
#include <cctype>
#include <sstream>
#include <fstream>
#include <print>
#include <cmath>
#include <string>
#include <vector>

// Current Character
#define c  m_source[m_currentCharIndex]
// Next Character
#define nc m_source[m_currentCharIndex+1]

bool isbinary(char chr) {
    return (chr == '0' || chr == '1');
}
bool ishex(char chr) {
    return ((chr >= 'a' && chr <= 'f') || (chr >= 'A' && chr <= 'F') || (chr >= '0' && chr <= '9'));
}
bool ishex(std::string s) {
    bool hex = true;
    for (auto& chr : s) {
        if (!ishex(chr)) {
            hex = false;
            break;
        }
    }
    return hex;
}
bool isdigit(std::string s) {
    bool digit = true;
    for (auto& chr : s) {
        if (!isdigit(chr)) {
            digit = false;
            break;
        }
    }
    return digit;
}

int8_t hex_string_to_int8(std::string s) {
    int8_t total = 0;
    for (int i = s.size() - 1, j = 0; i >= 0;j++, i--) {
        if (isdigit(s[i])) {
            total += std::stoi(std::string() + s[i]) * std::pow(16, j);
        } else if (ishex(s[i])) {
            s[i] = std::tolower(s[i]);
            total += (s[i] - 'a' + 10) * std::pow(16, j);
        } else {
            std::println(stderr, "ERROR: cannot convert non hex to int");
            exit(1);
        }
    }
    return total;
}
int8_t binary_string_to_int8(std::string s) {
    int8_t total = 0;
    for (int i = s.size() - 1, j = 0; i >= 0;j++, i--) {
        if (!isbinary(s[i])) {
            std::println(stderr, "ERROR: cannot convert non binary to int (the char is {} {})", j, i);
            exit(1);
        }
        total += std::stoi(std::string() + s[i]) * std::pow(2, j);
    }
    return total;
}
int8_t string_to_int8(std::string s) {
    int8_t total = 0;
    for (int i = s.size() - 1, j = 0; i >= 0;j++, i--) {
        if (!isdigit(s[i])) {
            std::println(stderr, "ERROR: cannot convert non digit to int (the char is {} {})", j, i);
            exit(1);
        }
        total += std::stoi(std::string() + s[i]) * std::pow(10, j);
    }
    return total;
}
Tokenizer::Tokenizer() {}
// NOTE:
// Lexing order should be
//  1. Single line comments
//  2. Multi line comments
//  3. Strings and Chars
//  4. Punctuation
//  5. Identifiers but check first if it's a keyword
//  6. Hex
//  7. Int
Tokenizer::Tokenizer(const std::string& path) {
    std::string source;
    std::stringstream contents_stream;
    std::fstream input(path, std::ios::in);
    contents_stream << input.rdbuf();
    source = contents_stream.str();
    input.flush();
    input.close();
    contents_stream.clear();
    m_source = source;
    m_filePath = path;
    m_currentLoc.inputPath = path;
    for(m_currentCharIndex = 0; m_currentCharIndex < source.size();) {
        // Checking Single Line Comments
        if ((std::string() + c) == ";") {
            while (c != '\n') {
                m_currentLoc.offset++;
                m_currentCharIndex++;
            }
        } else if (c == '\'') {
            Loc loc = m_currentLoc;
            m_currentLoc.offset++;
            m_currentCharIndex++;
            if (nc != '\'') 
                std::println(stderr, "[Error] Cannot work with strings now");
            m_tokens.push_back({.type = TokenType::IntLit, .loc = loc, .int_value = c});
            m_currentLoc.offset += 2;
            m_currentCharIndex  += 2;
        // Checking 1 Char Punctuations
        } else if (PUNCTUATION.contains(std::string() + c)) {
            Loc loc = m_currentLoc;
            std::string punct = std::string() + c;
            m_currentLoc.offset++;
            m_currentCharIndex++;
            m_tokens.push_back({.type = PUNCTUATION.at(punct), .loc = loc, .string_value = punct});

        // Checking identifiers
        } else if (isIdentStart(c)) {
            Loc loc = m_currentLoc;
            std::string identString;
            identString.push_back(c);
            m_currentLoc.offset++;
            m_currentCharIndex++;
            while (isIdent(c)) {
                identString.push_back(c);
                m_currentLoc.offset++;
                m_currentCharIndex++;
            }
            // Check Registers
            if (REGISTERS.contains(identString)) {
                m_tokens.push_back({.type = REGISTERS.at(identString), .loc = loc, .string_value = identString});
                continue;
            }
            // Check Instructions
            if (INSTRUCTIONS.contains(identString)) {
                m_tokens.push_back({.type = INSTRUCTIONS.at(identString), .loc = loc, .string_value = identString});
                continue;
            }
            m_tokens.push_back({.type = TokenType::ID, .loc = loc, .string_value = identString});

        // Check Int Lit
        } else if (ishex(c)) {
            Loc loc = m_currentLoc;
            std::string lit;
            int8_t intLit = 0;

            while (ishex(c)) {
                lit.push_back(c);
                m_currentLoc.offset++;
                m_currentCharIndex++;
            }

            if (c == 'H') {
                m_currentLoc.offset++;
                m_currentCharIndex++;
                intLit = hex_string_to_int8(lit);
            } else if (lit.back() == 'B' && isdigit(lit.substr(0, lit.size() - 1))) {
                m_currentLoc.offset++;
                m_currentCharIndex++;
                intLit = binary_string_to_int8(lit.substr(0, lit.size() - 1)); 
            } else if (lit.back() == 'D' && isdigit(lit.substr(0, lit.size() - 1))) {
                m_currentLoc.offset++;
                m_currentCharIndex++;
                intLit = string_to_int8(lit.substr(0, lit.size() - 1)); 
            } else if (isdigit(lit)) {
                intLit = string_to_int8(lit);
            } else {
                std::println(stderr, "{}:{}:{} Unkown int literal `{}`", loc.inputPath, loc.line, loc.offset, lit);
            }

            m_tokens.push_back({.type = TokenType::IntLit, .loc = loc, .int_value = intLit});
        // Skiping Spaces
        } else if (isspace(c)) {
            skipSpaces();
        } else {
            m_currentLoc.offset++;
            m_currentCharIndex++;
        }
    }

    m_tokens.push_back({.type = TokenType::EndOfFile, .loc = m_currentLoc});

    currentToken = &m_tokens.at(currentTokenIndex);
}

void Tokenizer::skipSpaces() {
    while (isspace(c)) {
        if (c == '\n') {
            m_currentCharIndex++;
            m_currentLoc.line++;
            m_currentLoc.offset = 1;
        } else if (c == '\t') {
            m_currentCharIndex++;
            m_currentLoc.offset += 4;
        } else {
            m_currentCharIndex++;
            m_currentLoc.offset++;
        }
    }
}

void Tokenizer::pushTokensAfterCurrent(Tokenizer* l) {
    if (l->m_tokens.back().type == TokenType::EndOfFile)
        l->m_tokens.pop_back();
    this->pushTokensAt(currentTokenIndex+1, l);    
}
void Tokenizer::pushTokensAt(size_t index, Tokenizer* l) {
    if (index > this->m_tokens.size()) std::println(stderr, "ERROR: trying to push a vector of tokens at invalid index");
    std::vector<Token> ts;
    for (int i = 0; i < index; i++) ts.push_back(m_tokens[i]); 
    if (l->m_tokens.back().type == TokenType::EndOfFile)
        l->m_tokens.pop_back();
    for (auto& t : l->m_tokens) ts.push_back(t); 
    for (;index < m_tokens.size(); index++) ts.push_back(m_tokens[index]); 
    m_tokens = ts;
    currentToken = &m_tokens.at(currentTokenIndex);
}
std::vector<Token> Tokenizer::getTokens() {
    return m_tokens;
}

void Tokenizer::getNext() {
    if (currentToken->type == TokenType::EndOfFile) {
        std::println("EndOfFile REACHED");
        return;
    }
    currentTokenIndex++;
    currentToken = &m_tokens.at(currentTokenIndex);// = &m_tokens.at(++m_currentTokenIndex);
}
bool Tokenizer::expectNext(TokenType tt) {
    return peek()->type == tt;
}
bool Tokenizer::expectNext(std::vector<TokenType> tts) {
    bool found = false;
    for(const auto& tt : tts) {
        if (peek()->type == tt) {
            found = true;
            break;
        }
    }
    return found;
}
bool Tokenizer::expectCurrent(TokenType tt) {
    return currentToken->type == tt;
}
bool Tokenizer::expectCurrent(std::vector<TokenType> tts) {
    bool found = false;
    for(const auto& tt : tts) {
        if (currentToken->type == tt) {
            found = true;
            break;
        }
    }
    return found;
}
bool Tokenizer::getAndExpectNext(TokenType tt) {
    getNext();
    
    return expectCurrent(tt);
}
bool Tokenizer::getAndExpectNext(std::vector<TokenType> tts) {
    getNext();

    return expectCurrent(tts);
}

Token* Tokenizer::peek() {
    if (currentToken->type == TokenType::EndOfFile) {
        std::println("EndOfFile REACHED");
        return &m_tokens[currentTokenIndex];
    }
    return &m_tokens[currentTokenIndex+1];
}


bool Tokenizer::isIdentStart(char Char) {
    return (isalpha(Char) || (Char == '_'));
}
bool Tokenizer::isIdent(char Char) {
    return (isalnum(Char) || (Char == '_'));
}
bool Tokenizer::isEOF() {
    return (c == EOF);
}
std::string Tokenizer::tokenToString(Token t) {
    return printableToken.at(t.type);
}

